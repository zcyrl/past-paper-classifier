# Chapter sizes: Balance, Equalize all, own pages

- **Date:** 2026-12-25
- **Branch / worktree:** `feature/chapter-balance` → `../worktrees/chapter-balance`
- **Feature in FEATURES.md:** 1. Get papers, 3. Build booklet, 4. Review & fix, Create a test

## Linked to
- `core/sizing.py` (new): `exam_weights`, `allocate`, `merge_thin`, `rank`, `fill`, `plan`, `grouping_of`
- `core/booklet.py`: `seg_fit` / `label_heights` / `contents_chunks` (the page breaks; the planner uses the same functions, so a change
  here changes both), `periodic_table_page`, `build(periodic=)`, `decorate(plain_first=)`, `topic_heading`, `question_label`
- `core/preview.py:run_build` (plans, then saves the picked questions as `only` and `merged_chapters` in the `.review.json`)
- `core/exam_rules.py`: `BALANCE_WEIGHT`, `_fair_shares` (marks mode of Create a test)
- `core/extract.py`: `TURN_OVER_RE` · `core/pipeline.py:process` · `core/classify.py:find_duplicates` · `core/subject_algo.py:ChemAAnalyzer`
- `studio_worker.py` (`size_plan`), `static/studio/studio.js` + `studio.css` ("Chapter sizes" card)
- `tests/test_sizing.py`, `tests/test_cut_rules.py`

## What changed
A booklet used to print every matching question, so one chapter could have 70 questions and the next 2. "Chapter sizes" on
the Build screen now decides that. **Balance** reads the installed papers, works out the share of the marks each chapter
gets, shows it in a table, and hands out the pages in that proportion. **Equalize all** gives every chapter the same number of
pages. **My own pages** takes a number per chapter. **Everything** is the old behaviour. The total counts the whole PDF. Chapters
that stay under the minimum are merged with a neighbour, dropped or kept. Also new: question preference (mix, newest,
hardest), use earlier booklets' questions last, pick different questions, and a Periodic Table on the last page.
Create a test spreads its marks over the units instead of only chasing the total.

From checking the 9701 set: Cambridge's 2026 pages that only say "Turn over" are no longer printed; a paper that cannot be
read this time no longer wipes its questions from the library; the same question with other spacing is found as a repeat;
sodium halides with concentrated sulfuric acid is Group 17, not Equilibria; long chapter names shrink instead of being cut off.

## Works
- 9701 Paper 2 and Paper 4 at exactly 700 pages, and the full Papers 1, 3 and 5, no chapter under 15 pages. Every QR code
  was read from the rendered page and matched to its mark scheme.
- The planned pages matched the finished PDF in 7 other builds (9700, IAL, 4CH1, 4XCH1, 9990, 4MA1), chapter by chapter.
- Create a test, largest gap between a unit's marks and its fair share: 9700 P2 10 → 1, P4 18.5 → 1; 9701 P2 18.4 → 1.8, P4 23.1 → 2.
- Build screen in the browser (dark theme): Balance, Equalize all, My own pages with typing and Tab.

## Tested
- Automated: see the commit message for the count; new: `tests/test_sizing.py`, `tests/test_cut_rules.py`.
- 9701 sorted again with the new rule: 0 of 2,650 existing topics and 0 cuts changed; one more repeat found.

## Not tested
- Review screen with a merged booklet. Merge/drop, hardest and "use earlier questions last" by clicking. Light theme.
- The Create a test screen by clicking (only the picking itself).
- The Telegram bot and the old Streamlit pages have no size options: they still print everything.
- The new repeat rule and the "Turn over" rule on other subjects' libraries (they apply when papers are prepared again).

## Known limits
- 9701 Paper 5 tests stay about 10 marks uneven: its questions are too large to split.
- 2026 papers: PapaCambridge now stamps its copies "licensed for hosting on papacambridge.com only" with a trace ID, and the
  xtremepape.rs copies have scrambled text. The 13 affected 9701 files in the library are the xtremepape.rs ones; their questions were cut
  with positions read from the other copy (pages compared, identical). Preparing them again keeps the questions (see above).
- `9701_s24_qp_22` Q5 has no answers in the published mark scheme, so it is left out of booklets.

## Existing libraries
New users start on Balance. A saved Build screen without a size choice, and old booklets, keep "Everything".

## Rollback
`git revert <sha>`. Booklets already built keep their questions. The 9701 library got 80 new files and 257 questions on
2026-12-25; the database from before is next to it as `classifier.db.bak-20261225`.
