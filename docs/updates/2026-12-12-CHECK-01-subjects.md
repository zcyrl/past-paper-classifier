# CHECK 01 — Modular Chemistry subjects, paper sourcing and syllabus

- **Date:** 2026-12-12
- **Branch / worktree:** `feature/edexcel-chem-modular` → `../Classifier-worktrees/edexcel-chem-modular`
- **Feature in FEATURES.md:** Edexcel Chemistry — modular routes (4XCH1 and IAL YCH11)
- **Phase:** 1 of 4 (subjects + cross-paper sourcing + syllabus/purity). Items 2–4 were allowed only if this passed.
- **Confidence before starting:** ~65%. **After work:** the parts that can be proved are proved (syllabus bijection, live paper filters, tests); the parts that cannot (pre-2019 OL purity) are stated as impossible, not guessed.

## Linked to
- `core/subjects.py` — two new/renamed entries:
  - `chem_edexcel_igcse_modular` (4XCH1, port 8512, `subjects/chem_edexcel_igcse_modular`)
  - `chem_edexcel` (YCH11) kept its key and folder; its **level label** changed to “IAL (AS & A Level, Modular)”.
- `core/config.py` — profile for `chem_edexcel_igcse_modular` (file prefix `4XCH1`, category `lin`, paper word “Modular”, 2019–2026) and the `lin` category label range for `chem_edexcel` (2016+).
- `core/edexcel_chem_igcse_modular_papers.py` — new filename/source parser for 4WCH1/4WCH2 unit papers and 4CH1 linear papers.
- `core/edexcel_chem_papers.py` — `NAME_RE_LIN` now recognises 8CH0/9CH0 linear papers as category `lin`.
- `core/subject_algo.py` — `ChemEdexcelIGCSEModularAnalyzer` registered for the new key (see “Bug found” below).
- `core/papers.py`, `core/extract.py`, `core/exam_rules.py`, `core/difficulty.py`, `core/thresholds.py`, `core/booklet.py`, `core/studio.py`, `core/hub.py`, `launch.py`, `app_pages/*` — category plumbing (`lin`) and labels.
- `subjects/chem_edexcel_igcse_modular/{topics.json,sources.json,data,output}` — new subject.
- `subjects/chem_edexcel/topics.json` — every IAL unit gained `lin` in `categories` so 8CH0/9CH0 questions can be borrowed.
- `syllabuses/4XCH1_edexcel_igcse_chemistry_modular_specification.pdf` — copied into the app.
- `tests/` — updated subject registry/config tests.

## What changed
The app now has a third Edexcel chemistry route. `chem_edexcel_igcse` stays the linear 4CH1 subject; `chem_edexcel_igcse_modular` is the modular 4XCH1 subject (two units, 4WCH1/4WCH2, first examined June 2025); `chem_edexcel` is the existing IAL subject, relabelled as modular (YCH11) without renaming its key or folder.

Because modular unit papers only exist from 2025, the classifier sources questions across papers instead of pretending each unit has years of its own past papers:
- **OL modular:** 4CH1 linear papers are loaded as category `lin` (same 182 outcomes, same wording). The 4XCH1 syllabus JSON proves the 4XCH1↔4CH1 outcome mapping is a bijection.
- **IAL modular:** 8CH0/9CH0 linear papers are loaded as category `lin` and are allowed in every IAL unit; IAL unit papers remain `u1`…`u6`.

Purity: every paper is admitted by a filename/cover regex for its own code (4CH1, 4WCH1, 4WCH2, 8CH0, 9CH0, WCH11–16). 4CH1 was first examined in 2019, so there is no pre-2019 4CH1 paper that could be a legacy 4CH0 paper; the “old spec contamination” check that applies to Cambridge subjects is not applicable here. This is a limitation of the exam history, not a skipped check.

## Works
- Hub shows the new subject at port 8512; `chem_edexcel` shows “IAL (AS & A Level, Modular)”.
- OL modular pipeline completed: **42 papers → 393 questions → 392 classified (99.7%), 1 unclassified**. The remaining question (`4ch1_2cr_s20_qp_q01`) was classified during the CHECK-02 fix round; the bank is now 393/393.
- Classifier quality on the shared content: `tools/eval_topics.py tests/data_4ch1_topic_labels.json` → **372/393 = 94.7%** (the live 4CH1 subject scores 373/393 = 94.9% on the same labels; the 1-question difference is one paper-level decision).
- **Bug found in this audit and fixed:** a new subject key only gets its own analyzer if it is registered in `core/subject_algo.py:ANALYZERS`. Without that line the modular subject silently fell back to `BaseAnalyzer` and scored **84.0%**. It now uses `ChemEdexcelIGCSEModularAnalyzer` (a subclass of the 4CH1 analyzer that drops the "Paper 2C only" rule locks, because each modular unit paper takes both parts of every chemistry area). The two OL booklets were **re-classified and rebuilt** after the fix (see CHECK-02).
- AL `lin` reprocess: 47 papers / 415 questions; after adding `lin` to every unit, only **5/415** remain unclassified (98.8%). AL database is 1973 questions.
- The 5 unclassified IAL questions are shape/isomerism/ice-density wording and are documented in CHECK-03 as a known classifier gap, not silently dropped.

## Tested
- Automated: `~/.cache/past-paper-classifier/venv/bin/python -m unittest discover -s tests` → **29 tests OK**.
- Automated: syllabus build `python3 tools/make_modular_syllabus.py` → 4XCH1: 30 sub-topics, 182 outcomes, mapping is a bijection onto 4CH1; YCH11: 20 topics, 319 outcomes, units U1=78, U2=79, U4=87, U5=75.
- Manual: opened the hub and both subject pages; checked port 8512 and the level labels.

## Not tested
- No full UI click-through of every page in the modular subject after the last config edit (build/review pages were exercised through the build tools, not the browser).
- The IAL `lin` UI path was tested through the database/classifier, not by clicking “Linear” in the review screen.
- 4XCH1 unit papers from 2025 are few; the classifier has not seen a real 4WCH1 paper other than those present in the folder.

## Known issues / follow-ups
- The live repo (`../Classifier`) still has the old half-done folder rename (`subjects/chem_edexcel_modular`). It is reconciled at the filesystem level at the end of item 4; until then its tests are red. The worktree is the source of truth.
- `tools/eval_topics.py` marks 3 questions labelled “Unclassified” by hand as wrong even when the classifier finds a topic; those are label gaps, not classifier errors.

## Rollback
`git revert <sha>` for the code commit, and delete `subjects/chem_edexcel_igcse_modular/` if the subject must disappear. No database migration is involved; the existing `chem_edexcel` database only gained `lin` questions (safe to leave, but a revert should re-run `classify_all` to remove them from the old booklets' expectations).
