# Empty name and watermark by default

- **Date:** 2026-12-09
- **Branch / worktree:** `feature/empty-name-defaults` → `../Classifier-worktrees/empty-name-defaults`
- **Feature in FEATURES.md:** 3. Build booklet, and Create a test

## Linked to
- `static/studio/studio.js`: `S.build` defaults (`author`, `wm`), `resetSubjectLocalState` test defaults,
  Build inputs "Name on cover and footer" / "Watermark text", Test inputs "Name on paper" / "Watermark".
  These now have placeholders ("Leave empty for no name / no watermark").
- `studio_worker.py`: the build settings defaults (`normalized` in build settings and `prefs` in the build payload).
- `core/booklet.py` `build(...)` and `core/qr.py` `export_ms_images(...)`: default arguments.
- `app_pages/build.py`, `app_pages/test.py`: legacy Streamlit inputs.
- Data (not in git): saved `build_settings.json` values that were exactly the old default "Eng. Omar Adel"
  were cleared in `data/` (0625), `subjects/bio_a` (9700, watermark only), `subjects/chem_a` (9701),
  `subjects/chem_edexcel_igcse` (4CH1). Each file has a `build_settings.json.before-empty-names.bak` copy.
  Names the user typed (Dr. Mohamed Adel, M.Osama, …) were left alone.

## What changed
Every name box (cover/footer name and watermark, on Build and on Create a test) used to start as "Eng. Omar Adel".
They now start empty. The booklet and test code already skip an empty watermark and print nothing for an empty
name (checked: PyMuPDF accepts empty text), so leaving them empty gives a booklet with no name and no watermark.

## Works
- Defaults are empty in the code. The saved settings above no longer hold the old name.

## Tested
- Automated: `python -m unittest discover -s tests`: 6 tests pass. `node --check` on `studio.js`.
- Manual: `page.insert_text` and `get_text_length` with an empty string run without errors.

## Not tested
- A full booklet build and a full test build with both boxes empty. Look at the cover, contents header and footer:
  the cover has an empty line where the name was.
- The QR "text" mode answer with an empty author.

## Rollback
`git revert <sha>`. To bring back the saved names, copy each `build_settings.json.before-empty-names.bak` over
`build_settings.json`.
