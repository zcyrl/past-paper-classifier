# Architecture

How the app is put together, one section per part. Each section answers three questions:
**what it does**, **which files**, and **what it talks to**. When something breaks, find the section for the
screen or step that broke and start in its files.

```
 launch.py ──► studio.py (port 8500) ──serves──► static/studio/  (index.html + studio.css + studio.js)
                   │
                   │  /api/s/<subject>/...  proxied to
                   ▼
            studio_worker.py  (one process per subject, ports 18501+)
                   │  sets CLASSIFIER_SUBJECT, then uses
                   ▼
                 core/  ──reads/writes──►  subjects/<key>/  (topics.json, sources.json, data/, output/)
```

---

## 1. Launch and the desktop window

**What:** creates a Python environment once per computer (outside the synced folder), installs
`requirements.txt`, then opens the Studio in its own PyQt6 window, or in a browser if that fails.

| File | Role |
|---|---|
| `launch.py` | Entry point and flags: `--app`, `--browser`, `--install`, `--uninstall`, `--setup`, `--streamlit`. |
| `core/desktop.py` | App-menu and desktop icons for each OS, and runs the window. Standard library only. |
| `core/window.py` | The PyQt6 window (Qt WebEngine). Handles downloads and opens outside links in the browser. |
| `Start (…)`, `Install app (…)` | One per OS. Each just calls `launch.py`. |

**Talks to:** `studio.py` (starts it with `--no-browser`). Logs: `~/.cache/past-paper-classifier/app.log` (Linux).

## 2. Studio server

**What:** a single HTTP server on port 8500. It serves the UI files and fonts, answers `/api/hub` (the home-screen
list) and proxies every `/api/s/<subject>/…` call to that subject's worker, starting the worker on demand.
It also answers `/api/extract/…` itself (the PDF extractor is not tied to a subject): upload, list, cancel,
dismiss, zip, file, open folder, delete.
Each subject runs in its own process because `core/config.py` reads the subject once at import time.

| File | Role |
|---|---|
| `studio.py` | Server, worker lifecycle (`ensure_worker`, `stop_all`) and hub payload (`hub_payload`). |
| `core/subjects.py` | **The one list of subjects:** code, board, level, folder, port, syllabus PDF, links. |
| `core/extract_service.py` | PDF extractor jobs for the Studio: saves uploads, runs `tools/pdf_extract.py --progress-json` in its own process (one at a time), lists finished extractions from `output/extracted/`, zips and serves their files (never outside that folder). |

## 3. Subject worker (the API)

**What:** one per subject. A JSON API for everything the screens do: list and download papers, edit topics,
build booklets, review questions, create tests, history and storage. Long work runs as background jobs.

| File | Role |
|---|---|
| `studio_worker.py` | Every `/…` route a screen calls. Search for the route name, e.g. `"build"`. |
| `core/jobs.py` | Background job registry: progress, cancel, result. |

## 4. Studio UI (what you see)

**What:** a single-page app with no build step and no CDN, so it works offline inside the window.

| File | Role |
|---|---|
| `static/studio/index.html` | Shell: left rail (subjects + workflow steps) and the workspace. |
| `static/studio/studio.css` | **The look.** Tokens at the top (colours, fonts) for light and dark. Numbered sections inside. |
| `static/studio/studio.js` | All screens. `render<Screen>()` draws, `load<Screen>()` fetches. Router: `handleRoute()`. |

Screen → function map: Home `renderHub` · Get papers `renderPapers` · Topics `renderTopics` ·
Build `renderBuild` (+ `renderA4SheetHtml` live proof) · Review `renderReview` · Create a test `renderTest` ·
History `renderHistory`.

**Design rules** (keep new screens consistent): the Paper Sync theme, the same as the Past Paper Tracker
(`~/Projects/Past paper Tracker/src/index.css`). Warm cream `--bg`, mocha ink `--ink`, mocha-brown `--accent`.
Selected things get a soft `--accent-soft` fill. Cards have 14px corners, buttons 8px. Body text and headings are
serif (Anthropic Serif → Source Serif 4); buttons, labels and numbers are sans (Anthropic Sans → Atkinson
Hyperlegible Next). The Anthropic `.ttf` files are kept out of git (licence): copy them into `static/fonts/` on
each computer, or the open fonts take over. Never hard-code colours in JS. Use `var(--…)`.

## 5. Engine: getting papers

**What:** works out each paper's code from its file name, builds download addresses per board, and downloads them.

| File | Role |
|---|---|
| `core/papers.py` | File-name parsing, exam codes, downloader (Cambridge via PapaCambridge first). |
| `core/maths_papers.py`, `core/edexcel_chem_*_papers.py` | Edexcel naming, identification from page 1, and Physics & Maths Tutor addresses. |
| `subjects/<key>/sources.json` | Download sites, editable in the app. |

## 6. Engine: cutting and sorting questions

**What:** the core pipeline. It cuts each question out of the vector PDF as rectangles (diagrams stay sharp),
matches the mark-scheme answer, sorts the question into a topic and finds repeats.

| File | Role |
|---|---|
| `core/pipeline.py` | Runs the steps for every paper in the folder. |
| `core/extract.py` | Cutting questions and mark-scheme answers into segments `(page, x0, y0, x1, y1)`. |
| `core/classify.py` | Keyword classifier that learns from your corrections. Duplicate detection. |
| `core/subject_algo.py` | Per-subject analysers: paper-sequence decoding, chapter-purity checks. |
| `core/db.py` | SQLite store. Hand edits (topic, exclude, notes) survive re-processing. |
| `core/config.py` | Paths and per-subject settings, chosen by `CLASSIFIER_SUBJECT`. |

## 7. Engine: topics and chapter groupings

| File | Role |
|---|---|
| `subjects/<key>/topics.json` | Units → topics → keywords. Booklet order. Include/exclude flags. |
| `core/grouping.py` | How topics become booklet chapters (many groupings, one sort). |

## 8. Engine: booklets, QR codes, print

| File | Role |
|---|---|
| `core/booklet.py` | Question booklet + matching mark-scheme booklet, contents page, headers. |
| `core/preview.py` | Build from Build-step settings. Writes `<booklet>.review.json` for the Review page. |
| `core/qr.py` | QR codes per question (link or offline text mode). |
| `core/cmyk.py` | Print-ready CMYK cover pictures. |

## 9. Engine: tests and difficulty

| File | Role |
|---|---|
| `core/exam_rules.py` | Syllabus rules per paper, which questions to pick, and the error messages. |
| `core/exam_pdf.py` | Test PDF + mark scheme PDF. |
| `core/thresholds.py` | Official grade thresholds: download, parse, cache. |
| `core/difficulty.py` | Question difficulty from thresholds, marks and command words. |

## 10. Legacy Streamlit UI

`python launch.py --streamlit` (menu) or `python launch.py <subject> --streamlit`. It uses the same `core/`.
`hub.py` is the old menu, `app.py` + `app_pages/*.py` are the old steps, `core/ui.py` holds their helpers.
Theme: `.streamlit/config.toml`. Keep it working, but build new features in the Studio.

## 11. Tools and tests

| Path | Role |
|---|---|
| `tools/edexcel_review.py` | Finds Edexcel papers that need a manual check, re-fetches and OCRs them, writes `manual_review/report.md`. |
| `tools/apply_topic_fixes.py` | Imports a JSON of hand-picked topics into one subject's DB. |
| `tools/new_feature.sh` | Starts an update: git worktree + branch + update note (see `WORKFLOW.md`). |
| `tools/pdf_extract.py` | PDF extractor: everything in a PDF (text, tables, pictures, diagrams, OCR for scans) to Markdown + images + JSON. Engine in `core/pdf_extract.py`; stand-alone, not used by the Studio. |
| `tests/test_smoke.py` | Wiring checks (compile, configs, static files, server routes). |

## Data (not in git)

`subjects/<key>/data/`: `papers/` (PDFs), `classifier.db` (questions + your fixes), `clean_v*/` and `cache/`
(rebuilt automatically), `covers/`, `thresholds/`, `build_settings.json`, `studio_activity.jsonl`.
`subjects/<key>/output/`: built booklets and tests. Physics 0625 uses the top-level `data/` and `output/`.
`output/extracted/`: PDF extractor results from the Studio (`<name>/<name>.md`, `images/`, `<name>.json`), and the
uploaded PDFs in `output/extracted/_uploads/` until their extraction is deleted.
