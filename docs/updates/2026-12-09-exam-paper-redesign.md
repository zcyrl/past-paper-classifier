# Exam-paper redesign of the Studio

- **Date:** 2026-12-09
- **Branch / worktree:** `feature/exam-paper-redesign` → `../Classifier-worktrees/exam-paper-redesign`
- **Feature in FEATURES.md:** Studio shell and home screen (every screen's look changes too)

## Linked to
- `static/studio/studio.css`: rewritten. Same class names, so `studio.js` markup keeps working. New tokens
  (`--margin`, `--margin-soft`) and new home-screen classes (`.paper`, `.q-row`, `.q-code`, `.q-marks`, …).
- `static/studio/studio.js`: `renderHub` (new question-paper index), `renderShell` (rail shows paper codes,
  top bar hidden on the home screen), `renderA4SheetHtml` accent colour.
- `static/studio/index.html`: bracket brand mark, plain theme labels (Light / Dark / Auto), rail headings.
- `static/fonts/`: Atkinson Hyperlegible Next + Mono, Source Serif 4 (added in the import commit).
- `tests/test_smoke.py`: new. The first automated tests in the repo.
- Depends on: `/api/hub` payload fields from `studio.py` `_subject_hub_entry` (code, name, board, level,
  questions, papers, checked, unclassified, topics, included, units, latest_booklet, running_jobs, …).

## What changed
The old look was a generic SaaS kit: rounded cards with coloured stripes, a "PC" logo tile, and Anthropic fonts that
could not be shared. The new look borrows from the exam paper itself. The paper is cool white, text is blue-black
ink, buttons are royal-blue ink, and an examiner-red margin rule marks only where you are or what needs attention.
The home screen reads like a question paper. Each subject's code sits in the left margin and the subject name is
the "question". The question count sits in the right margin in brackets, like marks. Subjects are grouped by
board and level (Cambridge IGCSE, Edexcel IGCSE, Cambridge AS & A Level, Edexcel AS & A Level). Subjects without
papers stay in their group, greyed, with a "Get papers" button instead of a separate shelf.

## Works
- Home screen, Build, Review, Get papers: checked by screenshot in headless Chromium at 1440×900, light and dark.
- Home screen at 420 px wide: rail stacks above the index.
- Counts and "need a topic" numbers match `/api/hub`.

## Tested
- Automated: `python -m unittest discover -s tests -v`: 6 tests, all pass (compile, subject configs, static
  files + fonts, no proprietary fonts referenced, JS syntax, server routes `/`, `/api/hub`, assets).
- Manual: opened `/`, `#/chem_o/build`, `#/chem_o/review`, `#/chem_o/papers` and compared before/after screenshots.

## Not tested
- Inside the real PyQt6 desktop window (Qt WebEngine): fonts and variable weights should work, but this hasn't been seen.
- Topics, Create a test and History screens after the restyle (same classes, not looked at).
- Review keyboard triage (the `.triage-row.active` style changed).
- Windows / macOS font rendering.
- Legacy Streamlit pages with the new theme in `.streamlit/config.toml`.

## Rollback
`git revert <merge sha>` brings back the old CSS/JS/HTML. The old CSS referenced Anthropic fonts that are no longer
in the repo, so after a revert it falls back to system fonts. No data or database changes.
