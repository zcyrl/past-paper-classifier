# Printed tests: no leaks between papers, no repeats, honest difficulty, full answer sheet

- **Date:** 2026-12-30
- **Branch / worktree:** `feature/test-paper-fixes` → `../worktrees/test-paper-fixes`
- **Feature in FEATURES.md:** Create a test (and Past papers, for the cutting of papers without bold text)

## Linked to
- `core/overlap.py` (new): `Answers` (leaks), `Repeats`
- `core/exam_rules.py:pick`: picks the multiple-choice paper last and asks `core/overlap.py`
- `core/difficulty.py`: `mcq_complexity`, `_weights_for`, the `_MCQ_*` patterns, `_analyze_one_raw`
- `core/exam_pdf.py`: `_alone` (new), `answer_sheet`, `summary_pages`, `build_test`
- `core/extract.py`: `extract_qp`, `_qp_candidates(max_x=)`
- `static/studio/studio.js`: a column title in `renderTest`
- `subjects/0610-biology/topics.json`: keyword "variegated"

## What changed
A printed 0610 test (30 multiple choice + 50 marks of theory) was reviewed by hand and had these faults:

- **Paper 2 gave Paper 4 away.** "What is the equation for aerobic respiration?" printed, as options, the equations three
  Paper 4 parts asked for. Multiple choice is now picked after the theory questions. A question is passed over when it
  prints an equation from their text or mark scheme, is about the same named equation, or shares seven words in a row
  with their mark scheme.
- **Two questions on the same formula.** A question whose words are 60 % the same (rare words count more) as one already
  picked is passed over. Both checks give way when nothing else is left, so a test never comes out short because of them.
- **Everything was "Hard".** The level leaned on the grade threshold of the whole paper, and any mention of magnification
  counted as a calculation. The level of a multiple-choice question now comes mostly from what it makes you do (statements
  to judge, data to read, sums, long options). The threshold counts 10 %. Its column is now headed "Level / paper's A
  grade".
- **The answer sheet stopped at 27.** It now uses as many columns as it needs.
- **Old question numbers and hidden neighbours.** Questions were clipped, so the rest of the page stayed in the file as
  hidden text. Each question now carries only its own text, and the old number is removed.
- **A blank second page in the mark scheme**, holding one footnote that did not apply.
- **Wrong topic** for the two variegated-leaf questions ("Biological molecules", now "Photosynthesis").
- **0610 w25/41 was cut wrongly** (found on the way). The PDFs since late 2024 have no bold text, and the rows 1-6 of a key
  table were taken for questions. Without bold numbers, only the numbers furthest left count.

## Works
- The same 0610 settings with 7 shuffles and an old 0620 test with 3: always 30 + 50 marks, no leak, no repeat, every
  chosen unit present. One 0610 test looked at page by page.
- On the original test the checks name exactly the reviewed faults: Q4 (leak), Q28 with Q30 (repeat).
- Cutting: 150 recent papers of six subjects compared, old against new. Only 0610 w25/41 changes, to its real six questions.

## Tested
- Automated: every file in `tests/`, OK. New: `tests/test_test_paper.py`.
- Manual: samples of each level read for 0610, 0620 and 9701. Questions compared pixel by pixel with the original pages for
  0610, 0620, 9701, 9700, 9990 and YCH11.

## Not tested
- The new column title in the Studio window (the script was only checked for syntax).
- Booklets: they still carry the hidden text of neighbouring questions.
- Leaks other than equations and copied phrases. A question that gives an answer away in other words gets through.
- Repeats in other words: two questions that both count the molecules in respiration can still meet in one test.
- Two theory questions are not compared with each other.
- Topics of 0610 w25/41 Q1 and Q2: the automatic one is "Size of specimens" with low confidence. Q1 is a key question, Q2
  is about the circulatory system. Set them by hand in Review.
- Figures keep the numbers of their old paper (Fig. 5.1 in Question 2).
- The time limit is the one typed on the page. The app suggests 80 minutes for this test.

## Rollback
`git revert <sha>`. The library of 0610 was prepared again for one paper and re-sorted; a revert does not undo that. Copy
from before: `backups/2026-12-30-before-test-paper-fixes/` next to the project.
