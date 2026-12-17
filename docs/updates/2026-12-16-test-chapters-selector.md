# Telegram bot: test step 1 lists all chapters (not only units)

- **Date:** 2026-12-16
- **Branch / worktree:** main tree (uncommitted when written)
- **Feature in FEATURES.md:** Telegram bot (see `docs/TELEGRAM.md`)

## Linked to
- `telegram_bot.py` (`default_test`, `sync_test`, `picked_test_chapters`, `screen_test_chapters`, `route` "tst" branch, `test_recap`, `test_settings`)
- `telegram_worker.py:act_info` (new `test_chapters`)
- `core/grouping.py:get/default_key` (the chapter list of the subject's default grouping)
- `tests/test_telegram_bot.py`

## What changed
In "Make a test", step 1 showed only the syllabus units (and chapters were reachable only through a
per-unit "Topics in picked units" drill-down). For 0620 that meant the 4 syllabus units appeared and the
teacher's 15 chapters never showed up; the modular subjects (YCH11, 4XCH1) already had a flat topic list.
Now every subject's step 1 is one flat **Chapters** list = the chapters of the subject's default grouping
(`groupings.default` in `topics.json`; for 0620 the 15 Dr. Mohamed Adel chapters; grouping unit headings
show as `U<n>` tags, the flat 0620 scheme has no tags). Tapping chapters toggles them ("All chapters" /
"Clear"); `sync_test` derives the test's topics (union of the picked chapters' topics) and units (units
containing a picked topic) for `test_settings`, paper-fit marks, the recap and plan preview. Defaults to
all chapters, so Preview plan works without first picking units. `modular_by_topic`/`units_for_topics`
and the unit/topic screens are gone.

## Works
- Driven through the real `on_callback` router (fake Telegram query): chem_o main test screen + chapters
  pages 1–2 show all 15 chapters ("Chapters: 15 of 15 picked · 4 units"), toggle a chapter (remaining 14),
  Clear (0 of 15, units/topics empty), All back to 15; 4XCH1 shows its 8 modular chapters tagged U1/U2;
  psych_a shows 48 chapters over 6 pages with U1–U10 tags.
- `test_plan` worker for chem_o Paper 4: all chapters → plan OK 8 questions / 78 marks; only "Acid and
  Base" → OK 4 questions / 44 marks (1 topic, unit Physical Chemistry); only "Fuels & Energetics" → OK
  2 questions / 31 marks (2 topics, Physical + Organic units); Clear → "Pick at least one unit" error.

## Tested
- Automated: `~/.cache/past-paper-classifier/venv/bin/python -m unittest discover -s tests -v` (result below).
- Manual: callback taps simulated against the test flow for `chem_o`, `chem_edexcel_igcse_modular`,
  `psych_a`; worker `test_plan` for chem_o subsets and 4XCH1.

## Not tested
- A live Telegram exchange on the teacher's phone.
- Building a test PDF from the bot with chapter-derived topics (plan validated; same `run_test` path as before).

## Rollback
`git checkout telegram_bot.py telegram_worker.py tests/test_telegram_bot.py docs/TELEGRAM.md` (files were
untracked/uncommitted at the time of writing); no data or database change.
