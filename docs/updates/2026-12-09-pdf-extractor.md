# PDF extractor: everything in a PDF to Markdown, with its pictures and diagrams

- **Date:** 2026-12-09
- **Branch / worktree:** `feature/pdf-extractor` → `../Classifier-worktrees/pdf-extractor`
- **Feature in FEATURES.md:** PDF extractor (stand-alone tool)

## Linked to
- `core/pdf_extract.py` (new): `extract_pdf()` → `_Extractor.run()`. Main parts: `_raw_lines` / `_merge_lines` /
  `_clean_chars` (rebuild lines from characters), `_scripts` / `_render_line` (sub/superscripts, bold, italic),
  `_Extractor._stats` (body size, heading sizes, repeated headers/footers/logos), `_drawings` / `_cluster`
  (bullets, text boxes, diagrams, ink), `_table_md`, `_blocks` (paragraphs, list items, headings, quotes),
  `_order` (reading order, two columns), `_page` (one page, OCR for scans).
- `tools/pdf_extract.py` (new): command line. `tests/test_pdf_extract.py` (new).
- Nothing in the Studio or the existing engine uses it yet; no existing code changed, only doc rows.

## What changed
A new tool that turns a PDF into `<name>/<name>.md` + `images/` + `<name>.json`:

```sh
~/.cache/past-paper-classifier/venv/bin/python tools/pdf_extract.py "~/Downloads/Edexcel IAL Chemistry" -o ~/extracted
```

Text comes out page by page with headings (from font size), paragraphs, bullet lists, bold/italic and
sub/superscripts as `<sub>`/`<sup>`. Tables become Markdown tables. Embedded pictures are saved as their original
JPEG/PNG (deduplicated); vector diagrams are rendered to PNG with the words written on them listed underneath.
Boxed panels (Worked Example, Exam Tip, examiner notes) become `>` quotes. Scanned pages get Tesseract OCR and a
picture of the page. Pages with handwriting or marking drawn in ink also get a page picture so the marks survive.
Headers, footers and logos that repeat on 35 %+ of pages are dropped. PDF bookmarks become a linked contents list.

Why characters are rebuilt: Save My Exams notes put each sub/superscript on its own overlapping text line and
leave a blank in the main line. PyMuPDF alone gives "(CH ) CBr"; the extractor merges the small line back in and
gives (CH<sub>3</sub>)<sub>3</sub>CBr. Merging is by x position with each run's order kept, because ligatures
("ff", "fi") have overlapping character boxes and a plain sort scrambled them ("difefrent").

Bugs found by running it on real PDFs, all fixed before this commit:
- ligatures scrambled by sorting characters by x;
- dotted answer lines threaded into handwriting ("..T..h..e"): a small line now only merges if it fits in the gaps;
- Worked Example boxes saved as pictures: text-dense regions are never diagrams, boxes become quotes;
- whole marked pages saved as one "diagram": regions over 60 % of the page are not diagrams;
- the Save My Exams footer logo counted as ink on every page: drawings repeated on most pages are ignored, and
  filled shapes count as ink only in bulk;
- dotted answer lines made 5.5 pt the "body" size, giving 309 headings on WCH11: sizes are counted from letters only;
- question text next to small-print notes became headings: a size carrying >12 % of the text is body text;
- vertical "DO NOT WRITE IN THIS AREA" lost its spaces and escaped the repeat filter;
- an off-page diagram region crashed PNG writing (9700 red-ink test): empty renders are skipped with a warning;
- a no-break space touching the next letter was dropped ("offstraight").

### Second commit: text drawn as shapes, parallel OCR
Save My Exams notes printed to PDF from an iPhone ("iOS Quartz PDFContext") have every letter drawn as a shape;
only a few symbols (Δ, θ) stay real text. Such pages ("outlined": under 30 characters of real text, 30+ small
filled shapes) are now OCR'd like scans, but keep their pictures, tables and diagrams; the real Δ/θ characters
replace OCR's guesses (`_inject_real_chars`: "AH" becomes ΔH); OCR pieces of one row are glued back
(`_merge_ocr_rows`); headings come from line height relative to the page; bullets OCR misreads as "=" and the
page header bar/footer are dropped; drawn letters never count as "ink".
`extract_pdf(jobs=…)` / `--jobs` splits the pages over worker processes (spawned, each with
`OMP_THREAD_LIMIT=1`: one page takes ~1.5 s that way, but over 100 s when 8 multi-threaded Tesseracts fight over
8 cores). Automatic for PDFs of 60+ pages. `progress=` callback and `--progress-json` for the Studio.
OCR calls the `tesseract` program directly and reads its TSV word boxes (`_ocr_lines`): ~1.5 s per page instead of
~8-25 s with PyMuPDF's built-in OCR on these pages. Each page's drawings are read once.

## Works
Final run on 31 PDFs (1,332 pages), all OK, checked by a script: every image link exists, no text page is empty,
no unreadable glyphs, 98-100 % of each PDF's words are in the Markdown (the missing ones are the removed
"Save My Exams / Your notes" footers and "Compilation / Page" headers).
- Edexcel IAL Chemistry AS (424 p) and A2 (400 p): about 2 minutes each; 638 pictures, 89 tables.
- Edexcel UK AS Chemistry, 21 files.
- Cambridge 0610/22 M16 and 0620/22 M16, Edexcel WCH11 J19: labelled diagrams with their labels (W X Y Z, A-D).
- 9990 / 9700 tests with handwriting fonts, red ink and examiner boxes.
- A picture-only PDF: OCR text + page pictures.
- Cambridge 9701 AS (583 p) and A2 (381 p) Save My Exams notes printed from an iPhone: all pages OCR'd with 8
  jobs; Δ and θ restored. OCR still garbles tiny subscript labels (ΔH<sub>sol</sub> comes out "ΔHs./θ").

## Tested
- Automated: `python -m unittest discover -s tests -v`: 26 tests OK (12 new in `tests/test_pdf_extract.py`,
  including a page whose letters are drawn as shapes with a real Δ on it, and jobs=1 vs jobs=2 giving identical output).
- Manual: read the Markdown for SME A2 pages 1-8 and 40-42 (formulas, tables, Worked Examples, bullets), the 9990
  marked test pages 1-2, 0610 page 3 and WCH11 page 5; looked at a contact sheet of the 0610 diagram PNGs.

## Not tested
- Two-column layouts (code path only), rotated pages, right-to-left text, forms.
- Equations made of drawn fraction bars / brackets come out flattened on one line.
- OCR quality depends on Tesseract (`eng` only); sub/superscripts are not detected on OCR pages, and headings
  on OCR pages come only from relative line height (scanned pages: no headings).
- Very large PDFs: memory is per page, but the JSON for 400 pages is several MB.
- Not in the Studio UI: command line only.

## Rollback
`git revert <sha>`. Only new files plus doc rows; no data or database changes.
