"""Make a mark-scheme variant of a classified cover: "UNIT N MARK SCHEME" instead of "CLASSIFIED".

The cover artwork already carries the qualification title, so only the last word of the
"UNIT N CLASSIFIED" line is repainted. Run once after changing a cover:

    CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular python tools/make_ms_covers.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import BASE  # noqa: E402

FONT = Path("/home/vom/.local/share/fonts/inir/montserrat/Montserrat-Bold.ttf")


def make(src: Path, dst: Path, unit: int):
    im = Image.open(src).convert("RGB")
    a = np.asarray(im)
    lum = a.mean(axis=2)

    # The template is the same for both units. Find the two text lines in the title block:
    # "EDEXCEL" then "UNIT N CLASSIFIED". Everything is scaled from the 1713x2400 master.
    scale = im.width / 1713
    y0, y1 = int(835 * scale), int(925 * scale)
    text_x, text_x1 = int(63 * scale), int(770 * scale)
    line = lum[y0:y1, 0:int(1000 * scale)] > 140
    ys, xs = np.where(line)
    if not len(xs):
        raise SystemExit(f"could not find the cover title line in {src}")

    # Background is the local dark panel; text is the cream used by the artwork.
    bg_region = a[y1:int(940 * scale), int(300 * scale):int(800 * scale)].reshape(-1, 3)
    bg = tuple(int(v) for v in np.median(bg_region, axis=0))
    text_px = a[y0:y1, 0:int(1000 * scale)][line]
    ink = tuple(int(v) for v in np.median(text_px, axis=0))

    draw = ImageDraw.Draw(im)
    draw.rectangle([text_x - int(8 * scale), y0 - int(4 * scale), int(790 * scale), y1 + int(4 * scale)], fill=bg)

    label = f"UNIT {unit} MARK SCHEME"
    target_w = text_x1 - text_x
    size = int(82 * scale)
    font = ImageFont.truetype(str(FONT), size)
    while draw.textlength(label, font=font) > target_w and size > 30:
        size -= 2
        font = ImageFont.truetype(str(FONT), size)

    # Match the cap height / baseline of the original line.
    live = a[y0:y1, text_x:text_x1].mean(axis=2)
    tys = np.where((live > 140).any(axis=1))[0]
    cap_top, cap_bottom = y0 + int(tys.min()), y0 + int(tys.max())
    bbox = draw.textbbox((0, 0), label, font=font)
    th = bbox[3] - bbox[1]
    ty = (cap_top + cap_bottom) / 2 - th / 2 - bbox[1]
    draw.text((text_x, ty), label, font=font, fill=ink)

    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, "JPEG", quality=95, subsampling=0)
    print(f"{dst}  ({im.width}x{im.height})")


def main():
    covers = BASE / "data" / "covers"
    for unit in (1, 2):
        src = covers / f"u{unit}.jpg"
        if not src.exists():
            continue
        make(src, covers / f"u{unit}_ms.jpg", unit)


if __name__ == "__main__":
    main()
