"""Smoke tests: fast checks that the app is wired together, run before every commit.

    ~/.cache/past-paper-classifier/venv/bin/python -m unittest discover -s tests -v

They do NOT download papers, cut questions or build booklets (that needs real PDFs and minutes of work).
What they prove: every module compiles, every subject's config files are valid, the Studio's static
files and fonts exist, and the Studio server answers its main routes. Anything beyond that is listed as
"not tested" in docs/FEATURES.md.
"""
from __future__ import annotations

import json
import py_compile
import re
import socket
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class Compiles(unittest.TestCase):
    def test_every_python_file_compiles(self):
        files = [p for p in ROOT.rglob("*.py")
                 if "subjects" not in p.parts and ".venv" not in p.parts and "__pycache__" not in p.parts]
        self.assertGreater(len(files), 20)
        for f in files:
            with self.subTest(file=str(f.relative_to(ROOT))):
                py_compile.compile(str(f), doraise=True)


class SubjectConfig(unittest.TestCase):
    def test_registry_and_files(self):
        from core.subjects import SUBJECTS, HUB_PORT
        self.assertEqual(HUB_PORT, 8500)
        ports = [s["port"] for s in SUBJECTS.values()]
        self.assertEqual(len(ports), len(set(ports)), "two subjects share a port")
        for key, s in SUBJECTS.items():
            with self.subTest(subject=key):
                for field in ("code", "name", "board", "level", "folder", "syllabus", "port"):
                    self.assertIn(field, s)
                folder = ROOT / s["folder"]
                topics = json.loads((folder / "topics.json").read_text(encoding="utf-8"))
                self.assertTrue(topics.get("units"), "topics.json has no units")
                for u in topics["units"]:
                    self.assertTrue(u.get("name"))
                    self.assertIsInstance(u.get("topics", []), list)
                json.loads((folder / "sources.json").read_text(encoding="utf-8"))


class StudioStatic(unittest.TestCase):
    def test_static_files_and_fonts(self):
        studio = ROOT / "static" / "studio"
        for name in ("index.html", "studio.css", "studio.js"):
            self.assertTrue((studio / name).is_file(), name)
        css = (studio / "studio.css").read_text(encoding="utf-8")
        for font in re.findall(r"url\(\"/fonts/([^\"]+)\"\)", css):
            if font.startswith("Anthropic"):      # optional, not in git (licence); open fallbacks below
                continue
            with self.subTest(font=font):
                self.assertTrue((ROOT / "static" / "fonts" / font).is_file())
        for fallback in ("Source Serif 4", "Atkinson Hyperlegible Next"):
            self.assertIn(fallback, css, "the open-licence fallback fonts must stay in the font stacks")

    def test_js_syntax(self):
        try:
            r = subprocess.run(["node", "--check", str(ROOT / "static" / "studio" / "studio.js")],
                               capture_output=True, text=True)
        except FileNotFoundError:
            self.skipTest("node is not installed")
        self.assertEqual(r.returncode, 0, r.stderr)


class StudioServer(unittest.TestCase):
    """Starts studio.py on port 8500 if nothing runs there, otherwise checks the running one."""

    @classmethod
    def setUpClass(cls):
        cls.proc = None
        cls.base = "http://127.0.0.1:8500"
        with socket.socket() as s:
            running = s.connect_ex(("127.0.0.1", 8500)) == 0
        if not running:
            cls.proc = subprocess.Popen([sys.executable, str(ROOT / "studio.py"), "--no-browser"], cwd=ROOT,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(60):
                time.sleep(0.25)
                with socket.socket() as s:
                    if s.connect_ex(("127.0.0.1", 8500)) == 0:
                        break

    @classmethod
    def tearDownClass(cls):
        if cls.proc:
            cls.proc.terminate()
            cls.proc.wait(timeout=10)

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as r:
            return r.status, r.read()

    def test_index_and_assets(self):
        for path in ("/", "/studio/studio.css", "/studio/studio.js", "/fonts/SourceSerif4-Variable.ttf"):
            with self.subTest(path=path):
                status, body = self.get(path)
                self.assertEqual(status, 200)
                self.assertGreater(len(body), 100)

    def test_hub_api(self):
        status, body = self.get("/api/hub")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIn("subjects", data)
        self.assertIn("totals", data)
        self.assertTrue(all("code" in s and "questions" in s for s in data["subjects"]))

    def test_extract_api_and_tools_entry(self):
        status, body = self.get("/api/extract")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIn("jobs", data)
        self.assertIn("extractions", data)
        _, index = self.get("/")
        self.assertIn(b'id="rail-tools"', index)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/api/extract/file/..%2F..%2Fstudio.py/x")
        self.assertEqual(cm.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
