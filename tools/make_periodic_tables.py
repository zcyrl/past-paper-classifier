"""Cut the Periodic Table page out of a real exam paper, for the last page of every chemistry test.

    python tools/make_periodic_tables.py [folder with subjects/]     (default: this app folder)

Writes static/periodic/<name>.pdf: only the table (turned sideways on a portrait page, as printed in the exam),
without the barcode, page number, footer and margin strips. Run it again when a board changes its table: point
SOURCES at a newer paper. core/exam_pdf.py:periodic_table_page puts the file into the tests.
"""
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
# 9CH0 prints the same table as the International A Level, in lower quality.
# name: (paper, page number, the part of the page to keep)
SOURCES = {
    "0620": ("0620-chemistry/data/papers/0620_w25_qp_42.pdf", 16, (58, 64, 536, 795)),
    "9701": ("9701-chemistry/data/papers/9701_w24_qp_42.pdf", 24, (90, 60, 504, 726)),
    "edexcel_igcse": ("4ch1-chemistry/data/papers/4ch1_2cr_s25_qp.pdf", 2, (62, 42, 530, 788)),
    "edexcel_a_level": ("ych11-chemistry-ial/data/papers/wch16_s25_qp.pdf", 16, (42, 56, 554, 780)),
}


def main(base: Path):
    out = ROOT / "static" / "periodic"
    out.mkdir(parents=True, exist_ok=True)
    for name, (paper, pno, box) in SOURCES.items():
        src = pymupdf.open(base / "subjects" / paper)
        doc = pymupdf.open()
        doc.insert_pdf(src, from_page=pno - 1, to_page=pno - 1, links=False, annots=False)
        page = doc[0]
        rect = pymupdf.Rect(box)
        page.clip_to_rect(rect)                # really removes what is outside, not just hides it
        cut = pymupdf.open()
        cut.new_page(width=rect.width, height=rect.height).show_pdf_page(
            pymupdf.Rect(0, 0, rect.width, rect.height), doc, 0, clip=rect)
        cut.subset_fonts()
        cut.save(out / f"{name}.pdf", garbage=4, deflate=True, clean=True)
        print(name, cut[0].rect, (out / f"{name}.pdf").stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT)
