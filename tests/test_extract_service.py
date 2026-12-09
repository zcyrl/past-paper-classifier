"""PDF extractor in the Studio (core/extract_service.py): upload, queue, finished list, zip, file access, delete.
Uses a temporary folder instead of output/extracted/ and a tiny generated PDF; runs in a few seconds.

    ~/.cache/past-paper-classifier/venv/bin/python -m unittest tests.test_extract_service -v
"""
from __future__ import annotations

import io
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

from core import extract_service as xs  # noqa: E402


def tiny_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 90), "Rates of Reaction", fontsize=20)
    page.insert_text((60, 130), "The rate of a reaction is the change in concentration per unit time.", fontsize=11)
    return doc.tobytes()


class ExtractService(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._saved = (xs.ROOT, xs.UPLOADS)
        xs.ROOT = Path(self.tmp.name) / "extracted"
        xs.UPLOADS = xs.ROOT / "_uploads"

    def tearDown(self):
        xs.ROOT, xs.UPLOADS = self._saved
        self.tmp.cleanup()

    def wait_done(self, timeout=90):
        end = time.time() + timeout
        while time.time() < end:
            if not any(j["status"] in ("queued", "running") for j in xs.listing()["jobs"]):
                return
            time.sleep(0.3)
        self.fail("extraction did not finish")

    def test_upload_extract_zip_file_delete(self):
        data = tiny_pdf()
        job = xs.add_upload("My Notes.pdf", io.BytesIO(data), len(data), {"ocr": "never"})
        self.assertEqual(job["status"], "queued")
        self.wait_done()
        lst = xs.listing()
        self.assertEqual(lst["jobs"], [])                       # finished jobs move to the list below
        self.assertEqual([e["folder"] for e in lst["extractions"]], ["My Notes"])
        self.assertEqual(lst["extractions"][0]["summary"]["pages"], 1)

        md = xs.file_path("My Notes", "My Notes.md")
        self.assertIsNotNone(md)
        self.assertIn("Rates of Reaction", md.read_text(encoding="utf-8"))

        blob, name = xs.zip_bytes("My Notes")
        self.assertEqual(name, "My Notes.zip")
        self.assertIn("My Notes/My Notes.md", zipfile.ZipFile(io.BytesIO(blob)).namelist())

        self.assertTrue(xs.delete("My Notes"))
        self.assertEqual(xs.listing()["extractions"], [])

    def test_refuses_bad_input_and_paths(self):
        with self.assertRaises(ValueError):
            xs.add_upload("notes.txt", io.BytesIO(b"hello"), 5, {})
        with self.assertRaises(ValueError):
            xs.add_upload("fake.pdf", io.BytesIO(b"hello world"), 11, {})
        with self.assertRaises(ValueError):                     # cut-off upload
            xs.add_upload("short.pdf", io.BytesIO(b"%PDF-1.7"), 1000, {})
        xs.ROOT.mkdir(parents=True, exist_ok=True)
        for name, rel in (("..", "x"), ("_uploads", "x"), ("a/b", "x"), ("", "x")):
            self.assertIsNone(xs.file_path(name, rel))
            self.assertIsNone(xs.zip_bytes(name))
            self.assertFalse(xs.delete(name))
        (xs.ROOT / "ok").mkdir()
        (xs.ROOT / "secret.txt").write_text("no")
        self.assertIsNone(xs.file_path("ok", "../secret.txt"))
        self.assertIsNone(xs.file_path("ok", "/etc/passwd"))


if __name__ == "__main__":
    unittest.main()
