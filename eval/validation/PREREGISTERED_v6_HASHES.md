# Validation v6 pre-registration: signed hashes (timestamp before the run)

Arsh signed the v6 pre-registration on **2026-12-15 07:10:32Z**, on a decision card ("Approve the
v6 test plan and its new-phones amendment as written?", option "Approved"). The signed texts are
two files. Their SHA-256 hashes are recorded here, on main and before the `validation-v6` tag, so
anyone can later check that the plan was fixed before the run:

| Signed text | SHA-256 |
| --- | --- |
| The v6 plan | `02d80ea6ac5cab1dc53154ae24ce1ae195fd73c460841c08d803566edcbb7bd2` |
| Amendment 1 (the held-out data) | `63d9ba4963656cf2373bd5710d3001876b37ff591ba6d7b8fdb686c6068393e2` |

The full texts are not in the repo yet. They name the held-out data, and development threads must
not see that before the code is frozen. After the tag, each joins the repo as its own file, byte
for byte as signed, so a plain `sha256sum` of each matches its row above:
`eval/validation/PREREGISTERED_v6.md` (the plan) and `eval/validation/PREREGISTERED_v6_AMENDMENT_1.md`
(amendment 1). A test will check both. Until then, `score_hickman.py --plan v6` scores against them (scorer 1.7.0).
