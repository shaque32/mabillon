## 2026-12-30: Three lines on the site match the product again (#415)
- Changed: three sentences on getmabillon.com were out of date; Arsh approved the new wording on
  2026-12-30. `site/privacy.html` said the site has one script; it has two, and the second helps fill
  in the demo form. `site/index.html` now says that a claim is marked supported only after evidence
  for it is accepted, beside "You can override any status", and that Mabillon was tested on synthetic
  cases and on public test phones, never on a real case. The date at the top of the privacy page
  follows, as that page says it does, and `site/README.md` names the second script.
- Where: PR #415
- Verified: 2026-12-30: each new sentence compared with the approved text character for character,
  and with `site/main.js` and `site/demo.js`; tests/test_site_assets.py passes.
- Open: the same corrections to `docs/ONE_PAGER.md` and other customer pages come in a later PR.
- Affects: customer-facing claims
- Status doc: pending: section 12, below the table: add "The site says that Mabillon was tested on
  synthetic cases and on public test phones, never on a real case (approved 2026-12-30, #415). The
  scored validation runs on public test phones are runs 1 and 2 (iOS 15.3.1), v4 (Android 13) and v5
  (iOS 17.3 and Android 14); other runs there include the Android 12 shakedown and the scored import
  checks. The site and customer pages quote no figure from any of them."
