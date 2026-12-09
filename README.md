# Past Paper Classifier

A desktop app for teachers. It downloads Cambridge and Edexcel past papers, cuts every question out of the PDF,
matches it to its mark scheme and sorts it into a syllabus topic. From that library it prints **topic booklets**
and **exam-style tests**.

Subjects: Cambridge IGCSE 0625, 0620, 0610, 0580 · Cambridge AS & A Level 9700, 9701, 9990 ·
Edexcel International GCSE 4MA1, 4CH1 · Edexcel IAL Chemistry YCH11 · Edexcel A Level Chemistry 9CH0.

## Start it

```sh
python launch.py            # opens the Studio in its own window (first start installs everything)
python launch.py --browser  # the Studio in a normal browser tab, http://localhost:8500
python launch.py chem_o     # jump straight into one subject
```

On Windows, macOS and Linux you can double-click the `Start (…)` or `Install app (…)` file instead.
The full user guide (every step, every paper type, every subject) is in [`docs/USER_GUIDE.txt`](docs/USER_GUIDE.txt).

## Where things are

| Folder / file | What it is |
|---|---|
| `launch.py` | Entry point. Builds the Python environment once per computer, then starts the Studio. |
| `studio.py` | The Studio server on port 8500. Serves the UI and starts one worker per subject. |
| `studio_worker.py` | Per-subject API worker: papers, topics, build, review, tests, history. |
| `static/studio/` | The Studio UI: `index.html`, `studio.css` (the look), `studio.js` (every screen). |
| `static/fonts/`, `static/icon/` | Fonts and the app icon. Open-licence fonts are in git. Anthropic Serif/Sans (the Paper Sync look) are copied in by hand on each computer. |
| `core/` | The engine: cutting questions, sorting them into topics, building PDFs. No UI code. |
| `app.py`, `app_pages/`, `hub.py` | Legacy Streamlit UI (`python launch.py --streamlit`), kept as a fallback. |
| `subjects/<key>/` | One folder per subject: `topics.json` and `sources.json` are in git; `data/` and `output/` are not. |
| `topics.json`, `sources.json`, `data/` (top level) | Physics 0625. It keeps the original layout. |
| `syllabuses/` | Official syllabus PDFs, opened from the app. |
| `tools/` | Command-line helpers you run by hand (PDF extractor, Edexcel review, topic-fix import, new-feature worktree). |
| `tests/` | Smoke tests: run them before every commit. |
| `docs/` | Architecture, feature status, update notes, workflow. |

## The docs, and when to read them

- **[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)**: how the parts fit together, section by section. Read it before changing code.
- **[`docs/FEATURES.md`](docs/FEATURES.md)**: every feature, the files it lives in, and what has and hasn't been tested. Look here first when something breaks.
- **[`docs/WORKFLOW.md`](docs/WORKFLOW.md)**: how to add a feature. One git worktree per update, plus an update note.
- **[`docs/updates/`](docs/updates/)**: one note per update: what it touched, what works, what's tested, what isn't.

## Check it still works

```sh
~/.cache/past-paper-classifier/venv/bin/python -m unittest discover -s tests -v
```

These tests check wiring only: every module compiles, subject configs are valid, the Studio serves its pages and API.
They do not cut or build real papers. [`docs/FEATURES.md`](docs/FEATURES.md) says what has to be checked by hand.

## Not in git

Downloaded papers, databases (`classifier.db`, which holds your hand-fixed topics), covers and built booklets
are personal data, gigabytes in size, and binary. `.gitignore` explains each line. Back up `subjects/*/data/classifier.db`
and `data/classifier.db` some other way (cloud folder, USB).
