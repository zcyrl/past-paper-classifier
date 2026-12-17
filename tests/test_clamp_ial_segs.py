"""Regression test for tools/clamp_ial_segs.py truncating crops at table rows.

The clamp treated a results table's bare first-column numbers ("1", "2", ...) as the next
question's label and capped the crop right after the table header, silently dropping every
data row (74 questions in chem_edexcel). For question papers only a real stem line
("18 Next question ...") or another question's Total line may end a crop.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _load_tool():
    spec = importlib.util.spec_from_file_location("clamp_ial_segs", ROOT / "tools" / "clamp_ial_segs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ClampQpTable(unittest.TestCase):
    def test_qp_crop_survives_table_rows(self):
        import pymupdf
        tool = _load_tool()
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((40, 100), "17 The reaction between peroxide and iodide", fontsize=11)
        page.insert_text((66, 150), "Run", fontsize=11)
        page.insert_text((120, 150), "[H2O2(aq)] / mol dm-3", fontsize=11)
        for i, y in enumerate((180, 200, 220), 1):
            page.insert_text((66, y), str(i), fontsize=11)
            page.insert_text((120, y), "0.0210", fontsize=11)
        page.insert_text((110, 260), "Deduce the rate equation for this reaction.", fontsize=11)
        page.insert_text((40, 320), "18 This is the next question stem.", fontsize=11)
        lines = tool.PageLines(page)
        rect, why = tool.clamp(lines, (38, 90, 557, 300), 17, "qp")
        self.assertIsNotNone(rect, why)
        # must include the table rows + Deduce line (old bug cut at ~172, right after the header)
        self.assertGreater(rect[3], 250)
        # but must stop before the next question's stem
        self.assertLess(rect[3], 320)


if __name__ == "__main__":
    unittest.main()
