# PDF extractor in the Studio (Tools → PDF extractor)

- **Date:** 2026-12-09
- **Branch / worktree:** `feature/studio-extractor` → `../Classifier-worktrees/studio-extractor` (built on `feature/pdf-extractor`)
- **Feature in FEATURES.md:** PDF extractor (stand-alone tool), row "Studio"

## Linked to
- `core/extract_service.py` (new): `add_upload`, `_run_queue` / `_run` (runs `tools/pdf_extract.py --progress-json`
  in a subprocess, one at a time), `cancel`, `dismiss`, `listing`, `zip_bytes`, `file_path`, `open_folder`, `delete`.
- `studio.py`: `_extract_get`, `_extract_post`, and the `/api/extract` branches in `do_GET` / `do_POST` / `do_DELETE`.
- `static/studio/index.html`: "Tools" rail section (`#rail-tools`). `static/studio/studio.js`: route `#/tools/extract[/<name>]`
  in `handleRoute`, rail entry in `renderShell`, `renderExtract`, `uploadExtractFiles`, `pollExtract`, `viewExtract`,
  `mdToHtml` / `mdInline` (small Markdown renderer for the extractor's output). `static/studio/studio.css`: `.xp-*`.
- `core/pdf_extract.py`: leftover PDF metadata titles ("Microsoft Word - …", "untitled", file names) fall back to the file name.
- Tests: `tests/test_extract_service.py` (new), `tests/test_smoke.py` (`test_extract_api_and_tools_entry`).

## What changed
A "PDF extractor" entry under Tools in the left rail opens a page where you drop PDFs. Each upload is saved to
`output/extracted/_uploads/` and queued; the extractor runs in its own process (a crash never takes the Studio down)
and reports "Page n of N". Finished extractions are listed from disk (so they survive restarts) with their counts
(pages, headings, tables, pictures, diagrams, OCR pages) and buttons: View (renders the Markdown with its pictures
inside the Studio; links in the contents jump to the page), Download .zip, Open folder, Delete. Options: OCR
(only where needed / every page / never), keep headers and footers, save a picture of every page.
File access is limited to folders directly inside `output/extracted/` (no `..`, no `_uploads`).

## Works
- Chromium against this worktree's Studio (port 8500), light and dark: rail entry, drop box, options, a running job
  ("Page 4 of 36") with a queued one behind it, the finished list, the preview of 0610/22 M16 with diagrams.
- API driven with curl: upload (non-PDF refused), progress, list, zip (27 files), md/png served, five path-traversal
  attempts → 404, cancel of a queued job, delete.

## Tested
- Automated: `python -m unittest discover -s tests -v`: 29 tests OK (2 new in `tests/test_extract_service.py`, 1 new smoke test).
- Manual: the Chromium checks above.

## Not tested
- Inside the PyQt6 window: drag-and-drop from the file manager, the .zip download dialog, Open folder (xdg-open).
- Windows/macOS (`os.startfile` / `open` for Open folder).
- Very large uploads through the window (225 MB worked on disk with the command-line tool; the upload path reads
  in 1 MB chunks but was only tried with small files).
- Two Studio windows uploading at once (one shared queue, should be fine).

## Rollback
`git revert <sha>`. Extractions stay in `output/extracted/` (not in git); delete that folder by hand if wanted.
