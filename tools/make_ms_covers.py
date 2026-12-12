"""Make a mark-scheme variant of a classified cover: "UNIT N MARK SCHEME" instead of "CLASSIFIED".

The cover artwork already carries the qualification title, so only the last word of the
"UNIT N CLASSIFIED" line is repainted. Works for the IAL (WCH11-WCH16) and the IGCSE
modular (4XCH1) covers, which share the same 1713x2400 template.

    CLASSIFIER_SUBJECT=chem_edexcel python tools/make_ms_covers.py
    CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular python tools/make_ms_covers.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import BASE, SUBJECT  # noqa: E402

FONT = Path("/home/vom/.local/share/fonts/inir/montserrat/Montserrat-Bold.ttf")


def find_title_line(im: Image.Image) -> tuple[int, int, int, int]:
    """Bounding box of the last cream text line ("UNIT N CLASSIFIED") in the title block."""
    lum = np.asarray(im.convert("RGB")).mean(axis=2)
    limit = int(0.55 * im.width)
    rows = (lum[:, :limit] > 140).sum(axis=1)
    runs, start = [], None
    for y, v in enumerate(rows):
        if v > 100 and start is None:
            start = y
        elif v <= 100 and start is not None:
            if y - start > 5:
                runs.append((start, y))
            start = None
    if start is not None and len(rows) - start > 5:
        runs.append((start, len(rows)))
    lower = [r for r in runs if r[0] > 700]
    if not lower:
        raise SystemExit("could not find the cover title line")
    y0, y1 = lower[-1]
    band = lum[y0:y1, :limit] > 140
    xs = np.where(band.any(axis=0))[0]
    return int(xs.min()), y0, int(xs.max()) + 1, y1


def make(src: Path, dst: Path, unit: int):
    im = Image.open(src).convert("RGB")
    a = np.asarray(im)
    x0, y0, x1, y1 = find_title_line(im)
    # Match the original's cream ink and the dark panel behind it.
    text_px = a[y0:y1, x0:x1].reshape(-1, 3)
    ink = tuple(int(v) for v in np.median(text_px[text_px.mean(axis=1) > 140], axis=0))

    draw = ImageDraw.Draw(im)
    # Fill only the title line, row by row, from the clean left margin so the panel's
    # vertical gradient survives (a flat block would be visible on the textured artwork).
    for y in range(max(0, y0 - 6), min(im.height, y1 + 8)):
        bg = tuple(int(v) for v in np.median(a[y, :max(1, x0 - 10)], axis=0))
        draw.line([(max(0, x0 - 10), y), (min(im.width, x1 + 40), y)], fill=bg)

    label = f"UNIT {unit} MARK SCHEME"
    target_w = x1 - x0
    cap_h = y1 - y0
    size = int(cap_h * 1.45)
    font = ImageFont.truetype(str(FONT), size)
    while draw.textlength(label, font=font) > target_w and size > 24:
        size -= 2
        font = ImageFont.truetype(str(FONT), size)
    bbox = draw.textbbox((0, 0), label, font=font)
    th = bbox[3] - bbox[1]
    ty = (y0 + y1) / 2 - th / 2 - bbox[1]
    draw.text((x0, ty), label, font=font, fill=ink)

    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, "JPEG", quality=96, subsampling=0)
    print(f"{dst}  ({im.width}x{im.height})  {label}")


def main():
    covers = BASE / "data" / "covers"
    units = range(1, 7) if SUBJECT == "chem_edexcel" else (1, 2)
    for unit in units:
        src = covers / f"u{unit}.jpg"
        if not src.exists():
            continue
        make(src, covers / f"u{unit}_ms.jpg", unit)


if __name__ == "__main__":
    main()
