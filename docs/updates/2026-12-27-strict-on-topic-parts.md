# Create a test: Strict keeps the on-topic parts of mixed questions, honest warnings

- **Date:** 2026-12-27
- **Branch / worktree:** `feature/strict-on-topic-parts` → `../worktrees/strict-on-topic-parts`
- **Feature in FEATURES.md:** Create a test

## Linked to
- `core/exam_rules.py`: `validate` (trimming, warnings), new `_on_topic_cuts`, `MIN_TRIM_MARKS`
- `core/subject_algo.py`: `BaseAnalyzer.analyze_scope` split in two, new `BaseAnalyzer.gate`; new fields on `ScopeAnalysis`
- `core/cut.py`: `part_bundles` now runs one at a time (lock)
- Shown by the Studio, the Telegram bot and the old Streamlit page (they print the messages as they come)

## What changed
**Mixed questions.** Strict used to throw away a whole structured question when one part tested another unit. Now
Strict and Balanced keep its opening parts, (a) up to the last one before the first off-topic part, using the cutter
of 2026-12-17 with the same safety rules. It never starts in the middle of a question. Each cut is checked again on its
own as in Strict, and leftovers under 3 marks are dropped. Broad still uses whole questions.

**Warnings.** "No verified questions on Unit X in your library" also appeared when the Difficulty filter had removed
them, and "try Balanced" was suggested even when it added nothing. Each empty unit is now reported by its real reason
(other difficulty / marks range / only mixed questions / really not in the library), units with the same reason share
one message, and a setting is suggested only when it gives more, with the number of marks it gives.

0610, Units 1-4, Paper 4, 2016-2025, Strict: Any 101 → 193 marks, Hard 8 → 22 marks.

## Works
- 0610 through `studio_worker.py` `/test/plan`: Units 1-4, Strict, Hard gives the new messages; Any fills 50/50 marks.
- 0610 test PDF and mark scheme with all 14 trimmed questions: every page looked at, nothing cut off or missing.

## Tested
- Automated: `python -m unittest discover -s tests`, run file by file: 82 tests OK (11 new, `tests/test_on_topic_parts.py`).
- Old code against new on copies of the real data (0610 excluded, 0620, 9700, 9701, 9990, 4CH1, YCH11, 4MA1): the
  whole questions used are identical, no selection has fewer marks.
- Every "What would give more" number compared with really switching to that setting: 115 checked, all right.
- Eight previews at once on the worker.

## Not tested
- Clicking through the Studio page or the Telegram bot (only the worker's answer was checked).
- 4XCH1, 9CH0, 0580 and physics on real data. Trimmed PDFs were only looked at for 0610.
- With a marks range set, the suggested numbers are a lower bound (questions that would be cut are not counted).
- Known limit, not new: a part the topic detector misreads stays misread. 0610 s16 43 Q4(b) (capillaries) counts as
  "Size of specimens" because it prints a magnification; m16 42 Q1(a) (cheek cells) counts as "Leaf structure".
- The first preview is up to about 4 s slower on big structured libraries (YCH11: 26 → 30 s), then as fast as before.

## Rollback
`git revert <sha>`. No data or database change.
