# Every question is checked against the current syllabus; fewer false warnings

- **Date:** 2026-12-30
- **Branch / worktree:** `feature/syllabus-check` → `../worktrees/syllabus-check`
- **Feature in FEATURES.md:** Topics and chapter groupings; Create a test

## Linked to
- `core/classify.py`: new `syllabus_from`, `refresh_removed`; `detect_removed` (now takes the year), `removed_in`, `classify_all`
- `core/exam_rules.py`: new `check_syllabus`; `library`, `validate` (warnings about empty units)
- `subjects/*/topics.json`: new `syllabus_from`, `removed_content` for 0610, 0620, 0625, 9700, 9701
- New `tools/syllabus_check.py`. `tools/cv_topics.py` passes the year too.
- Shown by the Studio, the Telegram bot and the old Streamlit page; booklets and Review read the saved flag.

## What changed
**Syllabus.** 0620 and 9700 had an empty removed-content list, so none of their old questions were ever checked: the
0620 test of 2026-12-28 had four out-of-syllabus items (three simple-cell questions, lime in soil). Each subject now says
when its current syllabus started (`syllabus_from`: 0610/0620/0625 2023, 9700/9701 2022, 9990 2024, 0580 2025). Papers
from that year on were set on it and are never flagged; older ones are checked against the list. The lists were written
from the syllabus PDFs in `Syllabuses/` plus the words that only older papers use. A changed syllabus without a list now
means its older papers are not used in tests, with a warning, instead of being used unchecked. A test checks the
questions when it is planned, so an old flag in the library no longer matters.

**Two old rules were wrong.** "base pair" (DNA) also hit "conjugate acid-base pair" in 9701, and the Contact process is
still in the 9701 syllabus (equilibria); only oleum is out.

**Warnings.** "No Paper 4 questions on Unit 4" was orange even when Paper 2 of the same test covers Unit 4, so nearly
every 0610 test had one. It is now a plain note; it stays orange when no paper of the test covers the unit.

Older questions left out: 0610 171 of 2255, 0620 315 of 2403, 9700 128 of 1232, 9701 56 of 2474, 0625 23 of 392,
9990 101 of 1038 (unchanged).

## Works
- The settings of the four last 0610 tests and the last 0620 test, planned again on copies of the libraries: the four
  0620 items are gone; the 0610 test of 2026-12-30 has no warning left; real shortages (22 of 50 marks) are still orange.

## Tested
- Automated: `python -m unittest discover -s tests`, run file by file: all OK (9 new, `tests/test_syllabus_check.py`).
- Every group read against the questions it hits, and run on current papers to find rules that are too greedy.
- Read all older questions the 0620 and most of those the 0610 test could pick: none out of syllabus.
- `--refresh` on copies of six libraries: only the `removed` column changes.

## Not tested
- The rules look for words. A question on removed content that uses none of them still gets through; `--gaps` helps to
  find such words. They are strict the other way: some answerable questions go too (measles as a wrong option in 9700).
- Clicking through the Studio page or the Telegram bot.
- A structured question with one removed part is left out of tests whole; its other parts are not rescued.

## Rollback
`git revert <sha>`, then `tools/syllabus_check.py --refresh` for each subject, or restore the libraries from
`backups/2026-12-30-before-syllabus-check/`.
