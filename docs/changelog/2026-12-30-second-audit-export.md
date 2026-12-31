## 2026-12-30: A case audited twice can be exported (#404)
- Changed: an assumption is stored once, by what it states, but its text also says when code filled it
  from the claim's wording, not the model. When a second audit made the same assumption the other
  way, the verdict's reasons quoted one text and the case held the other. The export was then
  refused ("the rules give other reasons than recorded"). Now the second audit's reasons quote the
  stored text, as the pages, a rules-only run and verify-bundle do.
  Adding a file with a new app sets it off: every claim's prompt lists the apps, so the model is
  asked again and may answer in another way.
- Where: main (#404, merged 2026-12-30)
- Verified: `tests/test_second_audit_export.py`, both orders, three export scopes. On the stored v5
  runs (2026-12-05), 5 of the 166 assumptions both passes share had another note, in 4 of 75 claims.
- Open: a case that already holds such a verdict needs one more audit before it can be exported. The
  note tells how the assumption was first made, not how each later audit made it.
- Affects: capabilities (export after a second audit). No verdict changes.
- Status doc: no change
