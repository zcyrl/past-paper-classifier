"""Extract everything written in PDFs - text, tables, pictures and diagrams - into Markdown.

    python tools/pdf_extract.py notes.pdf                       -> extracted/notes/notes.md (+ images/, notes.json)
    python tools/pdf_extract.py "~/Downloads/Edexcel IAL Chemistry" -o ~/extracted   every PDF in a folder
    python tools/pdf_extract.py paper.pdf --pages 1-3,7 --dpi 300
    python tools/pdf_extract.py scan.pdf --ocr always
    python tools/pdf_extract.py big.pdf --jobs 8                 split the pages over 8 processes

For each PDF you get a folder with:
  <name>.md     the whole document as Markdown, page by page (headings, paragraphs, bullet lists,
                sub/superscripts, tables, notes), with every picture and diagram linked in place
  images/       the pictures (original files where possible) and diagrams (rendered PNGs)
  <name>.json   the same content as structured data: page, kind, position, text, image (for scripts)

Headers, footers and logos repeated on most pages are left out (--keep-repeats keeps them). Scanned pages
are read with Tesseract OCR when it is installed. See core/pdf_extract.py for how it works.
Run it with the app's Python:  ~/.cache/past-paper-classifier/venv/bin/python tools/pdf_extract.py ...
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.pdf_extract import extract_pdf  # noqa: E402


def parse_pages(spec: str | None) -> list[int] | None:
    if not spec:
        return None
    pages = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            pages += range(int(a), int(b) + 1)
        else:
            pages.append(int(part))
    return sorted(set(pages))


def find_pdfs(paths: list[str]) -> list[Path]:
    out = []
    for p in paths:
        path = Path(p).expanduser()
        if path.is_dir():
            out += sorted(q for q in path.rglob("*") if q.suffix.lower() == ".pdf" and q.is_file())
        elif path.is_file():
            out.append(path)
        else:
            print(f"not found: {path}", file=sys.stderr)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("paths", nargs="+", help="PDF files or folders (folders are searched for PDFs)")
    ap.add_argument("-o", "--out", default="extracted", help="output folder (default: ./extracted)")
    ap.add_argument("--pages", help="only these pages, e.g. 1-5,9 (1-based)")
    ap.add_argument("--dpi", type=int, default=200, help="resolution of rendered diagrams (default 200)")
    ap.add_argument("--ocr", choices=("auto", "always", "never"), default="auto",
                    help="auto: OCR scanned pages only (default); always: every page; never")
    ap.add_argument("--keep-repeats", action="store_true", help="keep headers/footers repeated on most pages")
    ap.add_argument("--page-images", action="store_true", help="also save a picture of every page")
    ap.add_argument("--no-tables", action="store_true", help="do not look for tables (faster)")
    ap.add_argument("-j", "--jobs", type=int, default=0,
                    help="worker processes (default: automatic, one per core for PDFs of 60+ pages)")
    ap.add_argument("-q", "--quiet", action="store_true", help="no progress lines")
    ap.add_argument("--progress-json", action="store_true",
                    help="for programs (the Studio): print '@@progress <done> <total>' and '@@result <json>' lines")
    args = ap.parse_args(argv)

    pdfs = find_pdfs(args.paths)
    if not pdfs:
        print("No PDFs found.", file=sys.stderr)
        return 2
    out = Path(args.out).expanduser()
    log = (lambda *_: None) if args.quiet or args.progress_json else (lambda m: print(m, flush=True))
    prog = (lambda d, t: print(f"@@progress {d} {t}", flush=True)) if args.progress_json else None
    failed = 0
    for pdf in pdfs:
        try:
            rep = extract_pdf(pdf, out, dpi=args.dpi, ocr=args.ocr, keep_repeats=args.keep_repeats,
                              page_images=args.page_images, pages=parse_pages(args.pages),
                              tables=not args.no_tables, jobs=args.jobs, log=log, progress=prog)
        except Exception as e:  # keep going with the other files
            failed += 1
            print(f"FAILED  {pdf}: {type(e).__name__}: {e}", file=sys.stderr)
            continue
        if args.progress_json:
            import dataclasses
            import json
            print("@@result " + json.dumps(dataclasses.asdict(rep), ensure_ascii=False), flush=True)
        print(f"OK      {pdf.name}: {rep.summary()}")
        print(f"        -> {rep.markdown}")
        for w in rep.warnings[:5]:
            print(f"        ! {w}")
        if len(rep.warnings) > 5:
            print(f"        ! ... {len(rep.warnings) - 5} more warnings in {Path(rep.json).name}")
    print(f"\n{len(pdfs) - failed}/{len(pdfs)} PDFs extracted into {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
