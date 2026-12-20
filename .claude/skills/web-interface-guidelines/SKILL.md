---
name: web-interface-guidelines
description: Review Mabillon's app and report HTML/CSS (ui/, core/report/) against web interface guidelines for accessibility, focus, forms, tables and copy. Use only when asked to review or audit app or report UI; not for site/, Python logic, prompts or rules.
argument-hint: <file-or-pattern>
---

# Web interface guidelines, Mabillon edition

A read-only review of app and report UI code against Vercel's Web Interface Guidelines, with
the rules that don't fit Mabillon skipped or adapted. It reports findings. It edits nothing
unless the person asks for fixes afterwards.

## How it works

1. Read [references/command.md](references/command.md): the rules and the output format.
2. Read the Mabillon overrides below. They win over command.md wherever the two differ.
3. Read the files the person named (`$ARGUMENTS`). If none were named, ask which.
4. Report findings in command.md's terse `file:line` format, grouped by file. No preamble.

The rules are bundled. Never fetch rules or anything else from the network. This skill runs no
scripts and installs nothing.

## Source

`references/command.md` is upstream, unmodified, from
https://github.com/vercel-labs/web-interface-guidelines/blob/434b7f91364665f2f733b310ec54809bf8f37937/command.md

SHA-256: `d246b026f4f29b5823a9cc857f9edf3d2507002e055e32040cadeaf3b38e0234`

`LICENSE` is upstream's MIT license. `tests/test_web_interface_guidelines_skill.py` checks the
hash. To update, copy a newer command.md from a pinned upstream commit by hand (never with
`npx skills add`, which runs npm), then update the link, the hash here and the hash in the test.

## What Mabillon's UI is

- The app is server-rendered HTML from Python (`ui/pages.py`, `ui/app.py`, `ui/*_pages.py`),
  styled by CSS strings in `ui/theme.py` and `ui/css/*.py`. It runs no JavaScript. The CSP in
  `ui/app.py` forbids scripts, images and anything from outside the machine. Never propose a
  change to it (PRODUCT.md).
- The exported report is standalone HTML from `core/report/`, with its own CSS and no scripts.
- One light theme, vendored fonts, and a strict design system (`tests/test_design_system.py`):
  tokens only, one spacing scale, one type scale, one radius, no shadows, gradients or opacity
  shades, no `style=` attributes in `ui/pages.py`.

## Mabillon overrides

**Skip these command.md rules.** They need JavaScript or React, or the app has no such thing:
- Hydration Safety (the whole section).
- `onKeyDown`/`onKeyUp`/`onPaste` handlers, controlled inputs, `useState`, `nuqs`, `<Link>`.
- Virtualization libraries, layout reads and batched DOM writes.
- `preconnect` (nothing loads from outside), Images (the app CSP has `img-src 'none'`), video and
  GIF rules.
- Dark Mode and Theming (one light theme).
- `beforeunload` warnings.
- `Intl.*` and locale detection. Times follow the evidence rules instead: UTC plus the original
  offset and the raw source value.
- Title Case and `&` for "and". Mabillon uses sentence case and plain words.

**Adapt these rules to a page with no script:**
- "Focus first error on submit": the server re-renders the form with an error summary at the
  top that links to each field (`href="#field-id"`), and each error sits next to its field.
- "Spinner during request" and "loading states": a long job gets its own status page. A short
  form post needs no indicator.
- "Destructive actions need confirmation": a server-rendered confirm page or step, never an
  immediate action from one click.
- "URL reflects state": filters, tabs, sorting and paging are GET query parameters, so Back,
  reload and Cmd-click work. "Expanded panels" does not cover native `<details>` folds: they
  stay as they are. Only an open state the server sets belongs in the query.
- "Large lists": server-side paging or `content-visibility: auto`, never a library.

**Never apply to evidence text.** The rules on curly quotes, `…`, non-breaking spaces and
`text-wrap` apply to Mabillon's own interface copy only. Quoted records, messages, file names
and hashes must stay byte-exact, because code verifies every quote verbatim. Flag a UI string,
never a quoted record. Never hide part of cited text either: no `truncate`, `line-clamp-*`,
`text-overflow: ellipsis` or `overflow: hidden` on it. Let it wrap (`overflow-wrap: anywhere`)
or put it whole in a fold.

**The design system wins.** Never propose a shadow, gradient, opacity shade, new radius, new
color, off-scale size or inline style, even where command.md suggests one. Any fix must still
pass `tests/test_design_system.py`. A CSS or markup change under `core/report/` also needs a
`REPORT_VERSION` bump.

**Words.** Never propose copy that says guilty, innocent, leader, deleted or offline, or that
makes "not found" read as "did not happen". Verdict and provenance labels (supported,
contradicted, unproven, observed, derived, inferred, ai_reviewed, counsel_reviewed, confirmed)
are fixed: flag their styling or placement, never their wording.

## Scope

App and report UI only. Not `site/`: the founders own it, and its pipeline animation is never
touched. Not Python logic, prompts, verdict rules or any signed file.
