# Classifier accuracy, cleaner cutting, physics and maths papers

- **Date:** 2026-12-24
- **Branch / worktree:** `feature/classifier-accuracy` → `../worktrees/classifier-accuracy`
- **Feature in FEATURES.md:** 1. Get papers, 2. Topics and chapter groupings, 4. Review & fix, Tools

## Linked to
- `core/subject_algo.py`: `BaseAnalyzer._ASKS` / `apply_asks`, filled in by `ChemOAnalyzer` (0620) , `PhysicsAnalyzer` (0625) and `MathsEdexcelAnalyzer` (4MA1, which also ignores "give your answer correct to ...")
- `core/extract.py`: `QA_NOTES_RE`, `TABLE_ROW_RE`, `CONTROL`, `page_info`, `_qp_candidates(skip_rows)`, `extract_qp(n_expected)`, `extract_ms_theory` (start page)
- `core/pipeline.py:process` (second cut when the paper has more questions than its mark scheme)
- `studio_worker.py` `/review/questions` ("Suspicious first")
- `tools/cv_topics.py`, `tests/test_classifier_accuracy.py`

## What changed
Topics: a question is sorted by what it asks, not by what it mentions ("reaction at the anode" is Electrochemistry
even when the metal is aluminium). Cutting: the Qualitative Analysis Notes at the back of 0620 Paper 6 and 9701
Paper 3 are no longer glued to the last question or cut as questions; rows of a results table are no longer cut as
questions when the mark scheme shows there are fewer; a question number behind a hidden control character is found;
mark schemes headed "Indicative material" are read from their first page. "Suspicious first" now also uses what your
corrections taught the sorter.

## Works
- 0620 accuracy on exam sessions the sorter never saw (`tools/cv_topics.py`, 1,551 hand-checked questions):
  87.6 % before, 89.8 % after. The old 96.8 % was measured on the same questions it had learned from.
- The rules were written after reading those mistakes, so they were also checked on unlabelled 0620 papers:
  23 topics changed, 21 judged right, 1 debatable, 1 wrong (fixed since).
- 13 of the 15 9701 papers with a missing mark scheme are confirmed to match now. 90 questions (68 in 9701, 22 in 0620) lose the notes pages.
- 4MA1: 32 papers, 777 questions. Questions without a topic went from 55 to 15, and "Degree of accuracy" from 96 to 20.
  62 of 70 questions picked at random after the rules were written were right (3 of them debatable).
- 0625: 58 papers, 1,445 questions, every question has its answer. About 83 % of 130 topics judged by hand were right.

## Tested
- Automated: `python -m unittest discover -s tests`: 47 tests pass.
- Old and new code cut every structured paper of 9701, 0620, YCH11, 4CH1 and 9990: 5,891 questions identical; the only
  differences are the 90 above and 9701/33 March 2018, which gets its real Question 2 back.
- 13 MCQ papers (520 questions of 9701 and 0620) cut identically.
- "Suspicious first" called through the real worker on a copy of the 0620 library.

## Not tested
- Accuracy of 9700, 0610, 9701, 9990, 9CH0 and YCH11: too few hand-checked questions to score. No sorting rule changed there.
- Building a booklet with the re-cut questions. Clicking through the Review screen in the window.
- Tried and dropped, because they scored no better on unseen sessions: a logistic-regression learner (85.5 %) and
  matching against the most similar known questions (at best 87.7 %).

## Known limits
- 4MA1: 15 questions have no topic (formulas whose symbols are lost in the PDF text). Winter 2022, winter 2023 and June 2024 papers were not at the source.
- 0580 (Cambridge maths) has no papers and may have the same rounding-instruction problem; not looked at.
- 9701/22 June 2024 Q5, 0620/62 March 2019 Q4 and 9990/22 June 2020 Q10: the published mark scheme PDF stops early.
- 9701/31 November 2020 and similar papers can still show a question the scheme has no label for.

## Existing libraries
Questions already in a library keep their old cut and topic until the papers are prepared again. Preparing again
keeps hand-checked topics but replaces the cuts, including any repaired by the scripts in `tools/`. Back up `data/classifier.db` first.

## Rollback
`git revert <sha>`. Libraries prepared with this version keep their new cuts; restore the backed-up `classifier.db`.
