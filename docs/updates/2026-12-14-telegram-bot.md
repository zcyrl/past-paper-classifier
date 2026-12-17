# Telegram bot (phone front-end for the teacher)

- **Date:** 2026-12-14
- **Branch / worktree:** none yet — built in the main tree, uncommitted (`telegram_bot.py`, `telegram_worker.py`)
- **Feature in FEATURES.md:** new — see `docs/TELEGRAM.md` (add a FEATURES.md row when committing)

## Linked to
- `studio_worker.py:_build_check_info` (booklet settings normalisation, reused verbatim by `telegram_worker.py:act_build_check/act_build`)
- `core/preview.py:run_build/fetch_and_build`, `core/exam_pdf.py:run_test`, `core/exam_rules.py:validate/pick` (via worker actions `build`, `test_build`, `test_plan`)
- `core/pipeline.py:download_and_prepare/prepare` (worker `get_papers`/`prepare`), `core/preview.py:history`, `core/exam_pdf.py:tests` (worker `history`/`delete`)
- `core/subjects.py:SUBJECTS` (subject list + folders read directly by the bot process; no `core.config` import there)

## What changed
New files only (plus `python-telegram-bot` in `requirements.txt` and two git-ignore lines):
`telegram_bot.py` (menus / flow state / allow-list + `/pair` pairing via `TELEGRAM_PAIRING_CODE` / document
sending with >50 MB split), `telegram_worker.py` (one subprocess per subject per task, same
`CLASSIFIER_SUBJECT` isolation as `studio_worker.py`; JSON in on stdin, `@@PROG@@` progress lines on
stderr, result JSON file out), `Start Telegram Bot (Linux).sh`, `telegram.env.example`, `docs/TELEGRAM.md`,
`tests/test_telegram_bot.py`. The bot mirrors the Studio's Build and Create-a-test screens (all settings,
plan preview, auto-download of missing papers on build) plus Get papers, Library and History.
Review/topic-fixing and the PDF extractor are deliberately not on the phone.

## Works
- Worker `info`/`build_check`/`test_plan` verified against 9990 Psychology (categories, chapters, missing-file
  estimates and a full plan preview match the desktop engine).
- A real 1-chapter booklet and a real small test were built through the worker with progress events, then
  deleted again; `split` of a PDF into ≤45 MB parts verified.
- Every bot screen renders (all 12 subjects listed with question counts; empty subjects shown as empty).

## Tested
- Automated: `~/.cache/past-paper-classifier/venv/bin/python -m unittest discover -s tests -v`: 33 tests OK
  (incl. new `tests/test_telegram_bot.py`: module import, worker info + screen rendering, callback-data limit).
- Manual: worker subprocesses driven directly (psych_a info/build_check/test_plan/build/test_build/delete/split);
  `telegram_bot.py` with no token exits 2 with setup instructions.

## Not tested
- A live conversation against real Telegram (needs the owner's @BotFather token): send/receive, progress
  edits, cancel button, >50 MB split delivery, `/pair` flow on the teacher's phone.
- `get_papers` downloading from a live source (worker wiring reuses `download_and_prepare`, not run end-to-end).
- Windows/macOS start scripts (only Linux provided), PyQt/desktop untouched.

## Rollback
Delete the new files and revert the `requirements.txt`/`.gitignore` lines. No database or engine change;
booklets/tests built via the bot are ordinary `output/` files and stay valid after a rollback.
