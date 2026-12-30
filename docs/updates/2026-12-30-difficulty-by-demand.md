# Difficulty by what a question asks, and the review of two tests

- **Date:** 2026-12-30
- **Branch / worktree:** `feature/difficulty-by-demand` → `../worktrees/difficulty-by-demand`
- **Feature in FEATURES.md:** Create a test

## Linked to
- `core/difficulty.py`: `theory_demand`, `theory_score`, `scored_by_demand`, `load_ratings`, `score_pool`. Used by `core/exam_rules.py` (plan, pick) and `core/sizing.py`.
- `subjects/0610-biology/difficulty_ratings.json`, `subjects/0620-chemistry/difficulty_ratings.json` (new; part of `exam_rules._cache_sig`).
- `subjects/0610-biology/topics.json`, `subjects/0620-chemistry/topics.json`: `removed_content`.
- `core/booklet.py`: `place_segments`, `_between_barcodes` (every test and booklet).
- `core/exam_rules.py`: `pick`, `_spread_answers`.

## What changed
The level of a Paper 4 question came mostly from the grade threshold of its paper and from its length, so a long list of "state the name" could be Hard. Now each part is scored by what it asks for (state, describe, calculate, explain, suggest), weighted by its marks. This is used for 0610, 0620 and 0625 theory (extended) and 9700 AS/A2, where it followed hand ratings better than the old formula. 9701 was tried and did worse, so it keeps the old one; so do Edexcel, practical, core theory, maths and psychology. 360 questions of 0610 and 0620 were read and rated 1-5, and a rating overrules the formula.

The review also found: glasshouse questions (and the definition of "fitness") in 0610 and neutral oxides in 0620, none of them in the current syllabus and none on the removed lists; the same answer letter many times in a row; and the barcodes of 2024+ papers (top and foot of a page) printed with some questions.

## Works
- Agreement of level and hand rating (rank correlation, 1 = perfect) on questions neither formula had seen: 0610 theory 0.43 → 0.77 (12 questions), 0620 theory 0.50 → 0.86 (12), 0625 theory 0.48 → 0.84 (6), 9700 AS 0.67 → 0.97 (5), 9700 A2 -0.16 → 0.21 (5).
- The library: 40-60% of the questions of those papers change level; multiple choice changes only where rated (2-3%); other papers 0.
- New removed groups on the 0610 and 0620 library: 8 and 10 questions, each looked at.
- 2000 random 30-question tests: three equal answers in a row in 1574 before, 0 (0610) and 1 (0620) after.
- Barcodes: 1732 of the 4518 areas of 2024+ questions in five Cambridge subjects are trimmed and no line of a question is lost. 23 keep a sliver (under 4 pt) of the foot barcode, because a line of the question is right beside it.

## Tested
- Automated: every `tests/test_*.py`, passing (Telegram: 4 skipped). New tests in `test_test_paper.py` and `test_syllabus_check.py`.
- Manual: both hand-picked tests built with this code and looked at page by page.

## Not tested
- The ratings are one reader's (Claude's), from the text of the questions. They are not student results, and the samples above are small.
- Multiple choice is no better than before unless rated. A text formula did not get past about 0.55 there, and the attempts made 0625 and 9701 worse.
- 9701 (5 + 5 questions), Edexcel, practical and maths levels are as doubtful as they were.
- Answers in a row are only mixed when the test itself is mixed, not when it is sorted by unit or difficulty.

## Rollback
`git revert <sha>`. No data or database change.
