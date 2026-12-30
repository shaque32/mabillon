"""A case never loses its only recovery key without saying so (2026-11-04 walkthrough): Lock
waits until the key is written down, a key never confirmed is flagged after a restart, a new key
can be made with the passphrase, and an unfinished encryption is named in the case list."""

from __future__ import annotations

from pathlib import Path

import pytest

from core import encryption
from core.casework import protect
from tests.test_encryption import PASS, get, post


@pytest.fixture
def make_app(tmp_path: Path):  # noqa: ANN201
    from ui.app import App

    def make() -> App:
        a = App(home=tmp_path / "cases", port=8765, model_check=None)
        post(a, "/expert", name="Test Expert")
        return a

    return make


def _new_encrypted(app):  # noqa: ANN001, ANN202
    post(app, "/case/new", name="Key case", encrypt="1", passphrase=PASS, passphrase2=PASS)
    return app.case, app.recovery[1]


def test_lock_waits_until_the_recovery_key_is_written_down(make_app):
    app = make_app()
    case, key = _new_encrypted(app)
    post(app, "/case/lock")
    assert app.case == case and not protect.is_locked(case)  # refused, nothing lost
    assert "written it down" in (app.flash[0] if app.flash else get(app, "/setup").text)
    assert key in get(app, "/setup").text
    post(app, "/case/recovery/done", next="/setup")
    assert not protect.recovery_unconfirmed(case)
    post(app, "/case/lock")
    assert app.case is None and protect.is_locked(case)


def test_a_key_never_written_down_is_flagged_after_a_restart_and_a_new_one_works(make_app):
    app = make_app()
    case, old_key = _new_encrypted(app)
    assert protect.recovery_unconfirmed(case)
    protect.lock(case)  # the screen stops before "I have written it down"
    app = make_app()  # a restart: the key is gone from memory
    post(app, "/case/open", case=case.folder.name, passphrase=PASS)
    page = get(app, "/setup").text
    assert "may have no usable recovery key" in page and "Make a new recovery key" in page
    post(app, "/case/recovery/new", passphrase="not the passphrase at all")
    assert app.recovery is None
    post(app, "/case/recovery/new", passphrase=PASS)
    new_key = app.recovery[1]
    assert new_key != old_key and new_key in get(app, "/setup").text
    post(app, "/case/recovery/done", next="/setup")
    assert "may have no usable recovery key" not in get(app, "/setup").text
    protect.lock(case)
    with pytest.raises(encryption.WrongSecret):
        encryption.unlock(case.db, old_key)
    encryption.unlock(case.db, new_key)


def test_an_unfinished_encryption_is_named_in_the_case_list(make_app):
    app = make_app()
    post(app, "/case/new", name="Half case")
    case = app.case
    encryption.create_key(case.db, PASS)  # a key file, but the database is still plain
    assert protect.state(case) == "partial"
    listing = get(app, "/cases").text
    assert "Encryption not finished" in listing and "still readable on disk" in listing


def step_2(app) -> str:  # noqa: ANN001
    """Where the case's AI runs, which asks for the key and says where the one in use is kept."""
    return get(app, "/setup", open="model").text


def save_key(app, key: str, **form: str) -> None:  # noqa: ANN001
    """Step 2's form, with a key pasted: one form for the choice, the statement and the key."""
    post(app, "/cloud/case", mode="fast", allowed="1", api_key=key, **form)


HERE = "<b>Saved on this computer</b><small>Not encrypted. Every case without a key of its own"
IN_THE_CASE = "<b>Saved in this case, encrypted</b>"
ONLY = "name='scope' value='case'"  # the box: keep it in this case only


def test_the_cloud_key_line_names_where_the_key_is_and_it_can_be_removed(tmp_path, monkeypatch):
    from core.llm import cloud
    from ui.app import App

    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    config = tmp_path / "cloud.json"
    app = App(home=tmp_path / "cases", port=8765, model_check=None, cloud_config=config)
    post(app, "/expert", name="Test Expert")
    post(app, "/case/new", name="Plain case")
    assert ONLY not in step_2(app)  # a case that is not encrypted cannot keep it encrypted
    save_key(app, "sk-ant-FAKE-test-000000000000")
    assert HERE in step_2(app)
    post(app, "/case/new", name="Sealed case", encrypt="1", passphrase=PASS, passphrase2=PASS)
    post(app, "/case/recovery/done", next="/setup")
    page = step_2(app)
    assert HERE in page and "Keep it in this case only, encrypted with the case's key" in page
    save_key(app, "sk-ant-FAKE-sealed-00000000000", scope="case")
    page = step_2(app)
    assert IN_THE_CASE in page and "read only while the case is unlocked" in page
    post(app, "/cloud/key/remove")
    page = step_2(app)
    assert "Removed the Anthropic key saved in this case." in page and HERE in page  # the file's
    post(app, "/cloud/key/remove")
    page = step_2(app)
    assert HERE not in page and IN_THE_CASE not in page and "Remove the saved key" not in page
    assert "Step 2 of 5: Claude needs an AI key" in page
    assert "The key Mabillon gave you, or your firm's own key" in page


def test_a_key_pasted_in_an_encrypted_case_serves_every_case_by_default(tmp_path, monkeypatch):
    """A pilot examiner pastes the key Mabillon gave them once: saved from an encrypted case it
    goes on this computer, replaces a key sealed in that case, and the next case uses it too."""
    from core import encryption
    from core.llm import cloud
    from ui.app import App

    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    config = tmp_path / "cloud.json"
    app = App(home=tmp_path / "cases", port=8765, model_check=None, cloud_config=config)
    post(app, "/expert", name="Test Expert")
    post(app, "/case/new", name="First case", encrypt="1", passphrase=PASS, passphrase2=PASS)
    post(app, "/case/recovery/done", next="/setup")
    page = step_2(app)  # the box starts empty: every case, and what that means beside it
    assert f"{ONLY} form='cloud-choice'>" in page
    assert "Otherwise it is saved on this computer for every case, not encrypted" in page
    save_key(app, "sk-ant-FAKE-first-0000000000000")
    sealed = encryption.secret_path(app.case.db, cloud.CASE_SECRET)
    assert config.exists() and not sealed.exists()
    save_key(app, "sk-ant-FAKE-old-sealed-000000000", scope="case")
    assert sealed.exists()
    save_key(app, "sk-ant-FAKE-pilot-0000000000000")  # the box unticked
    assert not sealed.exists()  # the case's own key would otherwise win over the new one
    assert cloud.load_config(config, case_db=app.case.db).api_key.startswith("sk-ant-FAKE-pilot")
    assert HERE in step_2(app)
    post(app, "/case/new", name="Second case", encrypt="1", passphrase=PASS, passphrase2=PASS)
    post(app, "/case/recovery/done", next="/setup")
    assert cloud.load_config(config, case_db=app.case.db).api_key.startswith("sk-ant-FAKE-pilot")


def test_replacing_a_sealed_key_keeps_it_sealed_unless_every_case_is_chosen(tmp_path, monkeypatch):
    """A case that already holds a sealed key stands with the box ticked, so the next key is kept
    in it too unless its examiner unticks that, and a key sent to its own address without a choice
    is sealed as well: it never moves out of the case's encryption by itself."""
    from core import encryption
    from core.llm import cloud
    from ui.app import App

    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    monkeypatch.delenv("BAKER_ANTHROPIC_API_KEY", raising=False)
    config = tmp_path / "cloud.json"
    app = App(home=tmp_path / "cases", port=8765, model_check=None, cloud_config=config)
    post(app, "/expert", name="Test Expert")
    post(app, "/case/new", name="Sealed case", encrypt="1", passphrase=PASS, passphrase2=PASS)
    post(app, "/case/recovery/done", next="/setup")
    save_key(app, "sk-ant-FAKE-first-sealed-0000000", scope="case")
    assert f"{ONLY} checked form='cloud-choice'>" in step_2(app)
    post(app, "/cloud/key", api_key="sk-ant-FAKE-second-sealed-000000")  # no choice sent
    sealed = encryption.secret_path(app.case.db, cloud.CASE_SECRET)
    assert sealed.exists() and not config.exists()
    assert cloud.load_config(config, case_db=app.case.db).api_key.startswith("sk-ant-FAKE-second")
