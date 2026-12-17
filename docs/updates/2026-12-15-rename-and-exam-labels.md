# Folder rename + Edexcel exam label/heading fixes

- **Date:** 2026-12-15
- **Branch / worktree:** main tree (uncommitted when written)
- **Features in FEATURES.md:** Create a test; repo layout

## What changed
1. **Repo layout renamed** (outer folder `Classified app/`): `Classifier/` → `past-paper-classifier/`,
   `Classifier-worktrees/` → `worktrees/` (gitdir pointers repaired), loose files → `_archive/`
   (`psychology/`, `claude-outputs/`, `old-releases/`, `retired-fonts/`). Inside the repo every subject
   folder is now `subjects/<code>-<name>/` (e.g. `0620-chemistry`, `ych11-chemistry-ial`, `physics` —
   physics moved from the root layout into `subjects/physics/`). Subject *keys* are unchanged;
   `core/subjects.py` folder fields are the single source of truth. Docs/tools/tests references updated;
   historical `docs/updates/` notes intentionally keep their old paths.
2. **Exam label duplication fixed**: `core/exam_rules.py` chem_edexcel Paper titles repeated the
   "Unit N" that `Paper.name` adds, printing "Unit 4 · Unit 4 · …" on front pages, headings, running
   headers and mark-scheme summaries. Titles no longer repeat it. `exam_pdf.join_units` no longer
   doubles "Unit 4 Unit 4: …" on the front page.
3. **Heading overflow fixed**: `exam_pdf` section/front/summary/answer-sheet headings now shrink to fit
   (`_shrink_to_fit`) instead of running off the page.
4. **4XCH1 test papers registered**: `chem_edexcel_igcse_modular` was missing from `PAPERS`, so tests
   for it were impossible; U1/U2 (90 marks, first_year 2025) added.
5. **Tables cut after their header row (clamp tool bug)**: `tools/clamp_ial_segs.py` treated a results
   table's bare first-column numbers ("1", "2", … at x≈66pt) as the next question's label and capped
   QP crops there, dropping every data row — 74 questions in chem_edexcel (audit vs fresh extraction),
   e.g. WCH14 Jan 2023 Q17 printed the table header with no rows. For QP mode only a real stem line
   ("18 Next question …") or another question's Total may now end a crop (`is_boundary`); regression
   test in `tests/test_clamp_ial_segs.py`. The YCH11 library was force-reprocessed (148 papers /
   1,973 questions, manual topics preserved, DB backed up first) and re-audited: 0 truncated.

## Works
- Full suite 40 tests OK in the new location (`tests/test_exam_labels.py` pins 2–4;
  `test_sources.py` now builds paths from `SUBJECTS[subject]["folder"]`).
- Rebuilt the reported YCH11 U4 exam with the same settings: labels single, heading fits, "Covers" correct
  (regenerated copy deleted; the original file still has the old labels — rebuild it to refresh).
- Bot (`start classifier`) and desktop app (hub + YCH11 worker) verified live at the new paths.

## Not tested
- Windows/macOS launchers after the rename (scripts are relative to their own folder; desktop entry
  refreshed via `launch.py --install` on Linux only).
- 4XCH1 tests end-to-end (library currently holds only borrowed `lin` questions).
- Blank gaps inside questions are faithful to the source PDFs (verified against the source segment).

## Rollback
`git revert` the renames/commit when made; outer `_archive/`/`worktrees/` moves are plain folder moves.
Database `src` paths are absolute but `core.extract.local_path` remaps by filename, so relocating the
repo folder does not strand built booklets.
