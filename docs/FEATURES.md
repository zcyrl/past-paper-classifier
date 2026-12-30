# Feature status

**Start here when something breaks.** Each feature lists the files it lives in, what is known to work, what is
covered by automated tests, and what has **not** been tested. Update the matching row in the same commit
whenever you change a feature (see [`WORKFLOW.md`](WORKFLOW.md)).

Evidence levels used below:

- **Auto**: covered by `tests/test_smoke.py`. Runs in under a second.
- **Real use**: has produced real output in this folder (papers, booklets or tests on disk). Not re-checked automatically.
- **Not tested**: nobody has run it on real data yet, or there is no output on disk to prove it.

_Last reviewed: 2026-12-30 (section 2 and Create a test only)._

---

## Studio shell and home screen
| | |
|---|---|
| Files | `studio.py`, `static/studio/index.html`, `static/studio/studio.css`, `static/studio/studio.js` (`renderShell`, `renderHub`) |
| Works | Home screen lists all 12 subjects grouped by board + level, with counts. Rail, light/dark/auto theme. |
| Auto | Server answers `/`, `/api/hub`, CSS, JS and fonts. JS parses (`node --check`). Open fonts exist on disk and stay in the font stacks. |
| Not tested | Inside the PyQt6 window (only checked in Chromium). Windows/macOS rendering. Narrow screens below 820 px. |
| Fixes | [2026-12-09 keep scroll position on redraw](updates/2026-12-09-keep-scroll-on-select.md) (topic lists no longer jump to the top) |
| Last change | [2026-12-09 Paper Sync theme](updates/2026-12-09-papersync-theme.md) (replaced the [exam-paper redesign](updates/2026-12-09-exam-paper-redesign.md)) |

## Launch, install, desktop window
| | |
|---|---|
| Files | `launch.py`, `core/desktop.py`, `core/window.py`, `Start (…)`, `Install app (…)` |
| Works | Real use on Linux (Arch): environment in `~/.cache/past-paper-classifier/venv`, window opens. |
| Auto | Files compile. |
| Not tested | Windows and macOS installers in this version. `--uninstall`. |

## 1. Get papers (download + prepare)
| | |
|---|---|
| QR links | [2026-12-09 QR codes follow the real source](updates/2026-12-09-sync-sources-qr.md): `data/download_sources.json`; `tools/find_sources.py` for older papers |
| Last change | [2026-12-25 "Turn over" pages, scrambled papers, repeats](updates/2026-12-25-chapter-balance.md): 2026 pages that only say "Turn over" are skipped; an unreadable paper keeps its questions. [2026-12-09 British Student Room source](updates/2026-12-09-edexcel-bsr-source.md): read first for 4CH1, 4MA1, IAL; PMT fallback. BSR's file server is unreliable. |
| Files | `studio_worker.py` (papers routes), `core/papers.py`, `core/maths_papers.py`, `core/edexcel_chem_*_papers.py`, `core/pipeline.py`, `core/extract.py` |
| Works | Real use: 0620 (200 papers), 0610 (70), 9700 (130), 9990 (184), 4CH1 (44), YCH11 (101), 9CH0/8CH0 (47). |
| Auto | Compiles. `sources.json` valid for every subject. |
| Last change | [2026-12-24 cleaner cutting](updates/2026-12-24-classifier-accuracy.md): analysis notes and results-table rows are no longer cut as questions; 0625 run for the first time (58 papers, 1,445 questions), and 4MA1 (32 papers, 777 questions). [2026-12-24 cut-off questions](updates/2026-12-24-chem-periodic-table.md): old 9701 Paper 1 Section B questions carry their A-D key; last lines, margin labels and vertical bonds are kept (Cambridge). |
| Not tested | 0580: cutting has not been run on a full set in this version. Download sites can change their links at any time. |
| Known issues | 14 of 17 flagged Edexcel papers still need a manual fix: see `manual_review/report.md` (missing mark-scheme matches for YCH11, questions with no topic for 9CH0/8CH0). |

## Edexcel Chemistry: linear and modular routes
| | |
|---|---|
| Files | `core/subjects.py` (four Edexcel chemistry subjects), `core/config.py`, `core/edexcel_chem_igcse_modular_papers.py`, `core/edexcel_chem_papers.py`, `core/subject_algo.py` (`ChemEdexcelIGCSEModularAnalyzer`, `ANALYZERS`), `core/preview.py` (`cover_category`), `tools/build_modular_classifieds.py`, `subjects/4xch1-chemistry-modular/{topics,sources}.json` |
| Routes | `chem_edexcel_igcse` 4CH1 linear · `chem_edexcel_igcse_modular` 4XCH1 (port 8512) · `chem_edexcel` IAL YCH11 (already modular) · `chem_edexcel_linear` 9CH0/8CH0. Labels now say “(Linear)” / “(Modular)”. |
| Works | 4XCH1: 42 papers, 393 questions, 393 classified; `tools/eval_topics.py tests/data_4ch1_topic_labels.json` 375/393 = 95.4 %. IAL: 47 `lin` papers / 415 questions, 5 unclassified; DB 1,973 questions. Two 4XCH1 booklets (230 / 163 questions) and six IAL unit booklets (WCH11–WCH16) built with covers and per-question QR codes to the online mark scheme. |
| Auto | 29 tests. `topics.json`/`sources.json` load for every subject. |
| Not tested | No browser click-through of the modular subject after the last config edit; `lin` was checked through the DB, not by clicking “Linear” in Review. |
| Gotcha | A new subject key needs its analyzer registered in `core/subject_algo.py:ANALYZERS`; otherwise it silently uses `BaseAnalyzer` (4XCH1 fell from 94.7 % to 84.0 % that way). |
| Reports | [subjects](updates/2026-12-12-CHECK-01-subjects.md) · [classifieds](updates/2026-12-12-CHECK-02-classifieds.md) · [notes](updates/2026-12-12-CHECK-03-notes.md) |

## 2. Topics and chapter groupings
| | |
|---|---|
| Files | `subjects/<key>/topics.json`, `core/grouping.py`, `core/classify.py`, `core/subject_algo.py`, `studio.js` (`renderTopics`) |
| Works | Real use: every subject with papers has topics in booklets. |
| Auto | Every `topics.json` loads and has units. `tests/test_syllabus_check.py`: older questions on removed content are found, content still taught is kept. |
| Syllabus | Papers before `syllabus_from` are checked against `removed_content` (both in `topics.json`); `tools/syllabus_check.py` lists what is left out and what the rules may miss. It looks for words, so it is not perfect · [update note](updates/2026-12-30-syllabus-check.md) |
| Not tested | Merge/rename topics, then re-sort, on a large library. Custom grouping save. |
| Known issues | 4MA1: 15 of 777 questions have no topic. All other libraries: none (checked 2026-12-24). |
| 0620 accuracy | 89.8 % on exam sessions it never saw (`tools/cv_topics.py`), was 87.6 % · [update note](updates/2026-12-24-classifier-accuracy.md) |
| 0625 accuracy | About 83 % of 130 topics judged by hand. No label file yet. |
| 4CH1 accuracy | 94.9 % against hand labels of all 393 questions (`tools/eval_topics.py`), was 83.7 % · [update note](updates/2026-12-09-4ch1-booklets.md) |

## 3. Build booklet
| | |
|---|---|
| Files | `core/booklet.py`, `core/sizing.py`, `core/preview.py`, `core/qr.py`, `core/cmyk.py`, `studio_worker.py` (build routes), `studio.js` (`renderBuild`, `renderA4SheetHtml`) |
| Works | Real use: booklets on disk for 0620, 9700, 9990, YCH11, 9CH0. Live A4 proof on the Build screen. Chapter sizes (Balance by exam frequency, Equalize all, own pages) and exact total pages, checked on 9701 and 7 other builds. |
| Auto | `tests/test_sizing.py`: page counts match the real PDF, shares, floors, merging, picking. |
| Not tested | Building is not automated (needs real papers and takes minutes). QR "link" mode upload. Custom cover with a CMYK PDF source. Chapter sizes in light theme; Telegram bot and Streamlit still print everything. |
| Last change | [2026-12-25 chapter sizes](updates/2026-12-25-chapter-balance.md). [2026-12-09 empty name/watermark defaults](updates/2026-12-09-empty-name-defaults.md). A build with both boxes empty hasn't been run yet. |

## 4. Review & fix
| | |
|---|---|
| Files | `core/preview.py`, `core/db.py`, `studio_worker.py` (review routes), `studio.js` (`renderReview`) |
| Works | Real use: booklet preview page by page, "rebuild with new settings" banner. |
| Auto | None beyond compile. |
| Not tested | Keyboard triage shortcuts after the redesign. "Re-sort unchecked questions" on every subject. |

## Create a test
| | |
|---|---|
| Files | `core/exam_rules.py`, `core/overlap.py`, `core/exam_pdf.py`, `core/difficulty.py`, `subjects/*/difficulty_ratings.json`, `core/thresholds.py`, `studio.js` (`renderTest`), `static/periodic/` + `tools/make_periodic_tables.py` |
| Works | Real use: tests on disk for 9700 (10), 0620 (4), 9990 (2), 0610 (2), 9701. Chemistry tests end with the board's own Periodic Table; one test built and looked at in each chemistry subject (2026-12-24). |
| Auto | `tests/test_chem_periodic_table.py`: every chemistry subject gets a table page, other subjects don't. `tests/test_on_topic_parts.py`: Strict keeps the opening on-topic parts of mixed questions, warnings name the real reason. `tests/test_test_paper.py`: full answer sheet, no hidden text of other questions, no leaks or repeats, recall is not Hard, a rating overrules the formula, no three equal answers in a row, no barcode. |
| Not tested | Every paper of the Edexcel subjects. Grade-threshold download for every series. Trimmed mixed questions looked at on paper for 0610 only. Leaks and repeats in other words are not found. Levels: checked against small hand-rated samples; multiple choice, 9701, Edexcel, practical and maths still use the old formula. |
| Last change | [2026-12-30 difficulty by what is asked](updates/2026-12-30-difficulty-by-demand.md). [2026-12-30 leaks, repeats, difficulty, answer sheet](updates/2026-12-30-test-paper-fixes.md). [2026-12-30 checked against the current syllabus](updates/2026-12-30-syllabus-check.md). [2026-12-27 on-topic parts and honest warnings](updates/2026-12-27-strict-on-topic-parts.md). [2026-12-25 even marks per unit](updates/2026-12-25-chapter-balance.md). [2026-12-24 Periodic Table and cut-off questions](updates/2026-12-24-chem-periodic-table.md) |

## History & storage
| | |
|---|---|
| Files | `studio_worker.py` (history routes), `studio.js` (`renderHistory`) |
| Works | Lists booklets and tests, frees cached space. |
| Not tested | "Delete old booklets" and "clear clean copies" on a synced (cloud) folder. |

## Legacy Streamlit UI
| | |
|---|---|
| Files | `hub.py`, `app.py`, `app_pages/*.py`, `core/ui.py`, `.streamlit/config.toml` |
| Works | Kept as a fallback (`--streamlit`). Uses the Paper Sync theme, like the Studio (2026-12-09). |
| Auto | Compiles. |
| Not tested | **Not opened after the 2026-12-09 retheme.** Check the fonts load before relying on it. |

## PDF extractor (stand-alone tool)
| | |
|---|---|
| Files | `core/pdf_extract.py` (engine: `extract_pdf`, `_Extractor`), `tools/pdf_extract.py` (command line), `tests/test_pdf_extract.py` |
| Works | Real use 2026-12-09 on 31 PDFs, 1,330 pages: Save My Exams notes (Edexcel IAL Chemistry AS + A2, 824 pages; Edexcel UK AS, 21 files), Cambridge 0610/0620 and Edexcel WCH11 question papers, 9700/9990 tests with handwriting and red-ink marking, a scanned (picture-only) PDF, and 964 pages of Cambridge 9701 notes whose letters are drawn as shapes (OCR, 8 jobs). Every picture link resolves, 98-100 % of each PDF's words are in the Markdown (the rest are removed headers/footers). |
| Auto | `tests/test_pdf_extract.py`: headings, paragraphs, sub/superscripts on a separate text line, character and drawn bullets, ruled table, boxed text as a quote, vector diagram + label, embedded picture, annotation, header/footer removal, reading order, the command line, letters drawn as shapes (OCR + real Δ), parallel jobs give identical output. |
| Not tested | Two-column layouts (only the code path, no real two-column PDF). Rotated pages (`page.rotation` ≠ 0). Right-to-left text. Equations built from drawn fraction bars and brackets come out flattened (e.g. `rate / [D]` as one line). Password-protected PDFs are refused with a message. Studio page: drag-and-drop and Open folder inside the PyQt6 window (checked in Chromium only); Windows/macOS. |
| Studio | Tools → PDF extractor (`#/tools/extract`): upload, queue, progress, View (built-in Markdown preview), Download .zip, Open folder, Delete. Server: `core/extract_service.py`, `/api/extract/…` in `studio.py`; UI: `renderExtract`, `mdToHtml` in `studio.js`. See [2026-12-09 Studio extractor](updates/2026-12-09-studio-extractor.md). |
| Last change | [2026-12-09 PDF extractor](updates/2026-12-09-pdf-extractor.md), [2026-12-09 Studio extractor](updates/2026-12-09-studio-extractor.md) |

## Tools
| | |
|---|---|
| Files | `tools/edexcel_review.py`, `tools/apply_topic_fixes.py`, `tools/new_feature.sh`, `tools/cv_topics.py` (topic accuracy on unseen sessions, read-only) |
| Works | `edexcel_review.py --help` runs from its new place in `tools/`. |
| Not tested | A full `--fix` run since moving to `tools/` (paths were updated to the app folder). |
