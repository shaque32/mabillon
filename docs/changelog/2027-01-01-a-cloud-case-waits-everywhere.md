## 2027-01-01: A case set to the cloud waits on the command line too, and no line says otherwise (#377)
- Changed: `mabillon audit` and `mabillon claims propose`, on a case set to Fast whose cloud model
  cannot run (no key, a setting that is wrong, or a model that has not passed the signed stance
  test), printed the reason and went on with the local model. They now stop before any model is
  loaded or anything is written, with exit code 2 and the sentence that the app shows. That is what
  `docs/SECURITY_PRIVACY.md` already said of every case: it waits and says why, until that is fixed
  or this computer is chosen. The reason for a model that has not passed ended "so the local model
  labels it"; on the screen that was untrue, because the case waits there, and the words are gone.
- Where: PR #377
- Verified: `tests/test_cloud.py`: both commands with no key and with a model that has not passed
  load no model and leave the case's tables as they were, and go on to the local model once this
  computer is chosen. No real model was called.
- Open: a case where nobody has chosen yet where the AI runs, or where the cloud was chosen under an
  older wording of the statement, still runs on the local model from the command line; in the app it
  waits for the choice. Nothing of it leaves the computer.
- Affects: capabilities, privacy
- Status doc: pending: in the paragraph on the per-case cloud choice, change "waits in the app with
  the reason instead of running on the local model (#254)" to "waits with the reason, in the app
  (#254) and on the command line (#377), instead of running on the local model"
