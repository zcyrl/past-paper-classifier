# Periodic Table at the end of chemistry tests, and no more cut-off questions

- **Date:** 2026-12-24
- **Branch / worktree:** `feature/chem-periodic-table` → `../worktrees/chem-periodic-table`
- **Feature in FEATURES.md:** Create a test, 1. Get papers

## Linked to
- `core/exam_pdf.py`: `PERIODIC`, `periodic_table_page`, `build_test`, `front_page` ("The Periodic Table is printed on the last page.")
- `static/periodic/*.pdf` (one page each), made by `tools/make_periodic_tables.py` from real papers
- `core/extract.py`: `_response_key`, `extract_qp`, `page_info`, `trim(strokes)`, `_with_strokes`, `_widen`
- `core/booklet.py:place_segments(keep)`, used by tests and booklets for multiple choice
- `tests/test_chem_periodic_table.py`, `tests/test_classifier_accuracy.py` (both now keep their made-up papers out of `data/clean_v4`; the
  second one had replaced the clean copy of the real 9701/52 March 2019, which is rebuilt)

## What changed
**Periodic Table.** Every chemistry test (app and Telegram bot, same code) ends with the board's own table, sideways on a
portrait page as in the exam: 0620, 9701, one for 4CH1/4XCH1, one for YCH11 and 9CH0/8CH0 (the two print the same table).

**Cut-off questions.** 9701 Paper 1 up to 2021 has a Section B ("which of 1, 2 and 3 are correct?") whose A-D key is
printed once per page. The cutter gave it to the last question of the page *before*, so most of Q31-Q40 had no A-D
at all and Q30 had a key it didn't need. Now each Section B question carries the key, on the same page as the question.
Checking every 9701 paper for printed text that no question picked up found four more, fixed for all Cambridge subjects:
the last line squeezed against the footer (`[3]`, `[Total: 14]`, an answer line), graphs and axis labels reaching into
the margin, perfectly vertical bonds at the bottom of a structure (9701/12 Nov 2016 Q25), and "On the grid on page 5"
taken for a page footer. "2 mol dm-3 NaOH" at the start of a line is no longer Question 2 (9701/52 Nov 2016), and the
Periodic Table is no longer glued to 0620/21 June 2026 Q40.

## Works
- The 9701 test of 17 December rebuilt with the same 42 questions (same answers): every Section B question has its key, the 9701 table is the last page.
- One test built in each of the six chemistry subjects; first and last page looked at.

## Tested
- Automated: `python -m unittest discover -s tests`: 50 tests pass (2 skipped).
- All 260 9701 papers cut with old and new code: in Paper 1 only Q30-Q40 change (42 papers), plus the Q25 above. No
  question text is left outside the crops of Papers 1, 2 and 4.
- 0620, 0610, 9700, 9990 and 0625 (698 papers): same question lists, no crop got smaller. Mark-scheme cutting of 218
  9701 schemes identical.

## Not tested
- Building a booklet with the new cuts. Clicking through the Test screen in the window; sending a test from the bot.
- Edexcel cutting is unchanged on purpose (its cuts were checked and repaired by hand), so the same edge problems were
  not looked for there.

## Known limits
- 9701 tests don't include the "Important values, constants and standards" page.
- Two Paper 3 crops can show part of the examiner's I-VIII mark boxes.
- Difficulty: `core/difficulty.py` spots "which of 1, 2 and 3" questions by the words of the A-D key, which is no longer
  in their text. So the few Section B questions that had the key glued on lose that credit (P1 2019-2022: 66 -> 53 rated
  Hard or Very Hard, 5 of those now count as repeats). Giving the credit to all of Section B would make it 107 of 168, so
  that was left as a decision.
- Booklets made earlier keep the old cuts until they are built again.

## Existing libraries
9701 was prepared again after this update (backup: `backups/2026-12-24-before-periodic-table/9701-chemistry.db`). The other
Cambridge libraries keep their old cuts until "Prepare again".

## Rollback
`git revert <sha>`, and restore the backed-up `classifier.db` for the old 9701 cuts.
