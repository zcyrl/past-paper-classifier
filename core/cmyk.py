"""Print-ready pictures: turn any picture (PNG, JPG, WebP, TIFF, BMP or the first page of a PDF) into a CMYK JPEG.

Printers work in CMYK (cyan, magenta, yellow, black ink). A screen picture is RGB, and when a print shop converts
it on the fly the colours shift and dark areas come out muddy. Here the RGB -> CMYK step uses MuPDF's colour
management (ICC profiles), which also builds a proper black plate, so dark blues stay crisp.

Notes for whoever edits this:
  - MuPDF's own CMYK JPEG writer stores the inks in a way PDF readers show inverted (a negative picture), so the
    JPEG is written with Pillow, which uses the usual Adobe convention every reader understands.
  - A picture that already is a CMYK JPEG is kept byte for byte (no second, lossy re-encode).
"""
from __future__ import annotations

import io

import pymupdf
from PIL import Image

PRINT_DPI = 300
A4_WIDTH_IN = 8.27


def is_cmyk_jpeg(data: bytes) -> bool:
    try:
        im = Image.open(io.BytesIO(data))
        return im.format == "JPEG" and im.mode == "CMYK"
    except Exception:
        return False


def _from_pdf(data: bytes) -> bytes:
    """First page of a PDF -> picture bytes: its full-page picture as stored, or the page drawn at 300 dpi."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    page = doc[0]
    imgs = page.get_images(full=True)
    if len(imgs) == 1 and not page.get_text().strip():
        info = doc.extract_image(imgs[0][0])
        box = page.get_image_bbox(imgs[0][7]) if imgs[0][7] else page.rect
        if info.get("image") and box.width >= page.rect.width * 0.95 and box.height >= page.rect.height * 0.95:
            return info["image"]
    return page.get_pixmap(dpi=PRINT_DPI, colorspace=pymupdf.csRGB, alpha=False).tobytes("png")


def to_cmyk_jpeg(data: bytes, quality: int = 95) -> bytes:
    """Any picture -> CMYK JPEG bytes ready for printing. Raises ValueError if it is not a picture."""
    if data[:5] == b"%PDF-":
        data = _from_pdf(data)
    if is_cmyk_jpeg(data):
        return data
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as e:
        raise ValueError(f"not a picture ({e})") from e
    dpi = im.info.get("dpi") or (PRINT_DPI, PRINT_DPI)
    if im.mode == "CMYK":                                    # CMYK but not JPEG (e.g. TIFF): just re-save
        out = im
    else:
        if im.mode in ("RGBA", "LA", "P", "PA") or "transparency" in im.info:
            im = im.convert("RGBA")
            flat = Image.new("RGB", im.size, "white")        # transparent parts print as white paper
            flat.paste(im, mask=im.getchannel("A"))
            im = flat
        else:
            im = im.convert("RGB")
        old = pymupdf.TOOLS.set_icc(True)                    # colour-managed conversion (with a black plate)
        try:
            rgb = pymupdf.Pixmap(pymupdf.csRGB, im.width, im.height, im.tobytes(), False)
            cmyk = pymupdf.Pixmap(pymupdf.csCMYK, rgb)
        finally:
            pymupdf.TOOLS.set_icc(bool(old))
        out = Image.frombytes("CMYK", (cmyk.width, cmyk.height), cmyk.samples)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=quality, dpi=tuple(int(round(float(x))) for x in dpi[:2]), subsampling=0)
    return buf.getvalue()


def print_dpi_on_a4(data: bytes) -> int:
    """How sharp the picture prints when it fills an A4 page (300 is ideal, below ~200 looks soft)."""
    try:
        return int(Image.open(io.BytesIO(data)).width / A4_WIDTH_IN)
    except Exception:
        return 0
