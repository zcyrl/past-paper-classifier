# Telegram bot: chapter/unit lists show their topics (0620)

- **Date:** 2026-12-16
- **Branch / worktree:** main tree (uncommitted when written)
- **Feature in FEATURES.md:** Telegram bot (see `docs/TELEGRAM.md`)

## Linked to
- `telegram_bot.py` (`sync_test`, `toggle_test_chapter`, `test_unit_names`, `screen_test_chapters`,
  `screen_test_chapter_topics`, `screen_build_chapters`, `screen_build_chapter_topics`,
  `toggle_picked_chapter`, `screen_build_grouping`, route "bld"/"tst" `chtopics`/`togtopic`/`togchstay`)
- `telegram_worker.py:act_info` (new `build_unit_topics`)
- `tests/test_telegram_bot.py` (`test_0620_lists_show_topics_and_allow_topic_picks`)

## What was wrong
The selection lists showed only names, never what is inside them:

- Test step 1 and Booklet → Chapters listed chapter names only. For 0620 that hides the mapping
  entirely: chapter "Moles" is the topic *Stoichiometry & the Mole*, "Electrolysis" is
  *Electrochemistry*, "Bond & Structure" is *Bonding & Structure*, and chapters like
  "Atomic Structure" (topics *Atomic Structure* + *Periodic Table & Trends*, Units 1+2) or
  "Fuels & Energetics" (Units 1+3) span units with no indication. There was also no way to pick a
  single topic inside a chapter (the desktop test page has Units + an optional per-topic picker).
- The `U<n>` unit tag was gated on the grouping heading (`ch["unit"]`), which is `""` for 0620's
  flat Adel scheme, so the tags the worker already computed (`units=[1, 2]`, …) never showed.

## What changed
Both chapter lists now spell out each chapter's topics (and, for tests, its syllabus units) in the
message text and carry the correct `U<n>` tags. Every chapter has a **Topics ▸** drill-down:
in a test it lists the chapter's topics with individual toggles (`excluded_topics` in the test
state; `sync_test` subtracts them before deriving units, so `test_settings`/plan validation get
the narrowed list); in a booklet it lists the topics and toggles the whole chapter (the booklet
engine picks whole chapters). Tapping a topic of an excluded chapter includes that chapter.
The (currently unused) one-booklet-per-unit grouping screen likewise lists each unit's topics,
backed by the worker's new `build_unit_topics`.

## Works
- Simulated through the real `on_callback` router for `chem_o` (0620): chapters page shows topics
  + `U1, U2` tags; Topics ▸ on "Atomic Structure" excludes only *Periodic Table & Trends*
  (settings topics/units and recap update, then re-include); Clear + topic tap includes just that
  chapter; booklet "Moles" drills down to *Stoichiometry & the Mole* and toggles in place.
- Worker `test_plan` for 0620 Paper 4 with only chapter "Atomic Structure" minus *Periodic Table
  & Trends*: plan OK (10 questions / 80 marks, unit Physical Chemistry only).

## Tested
- Automated: `~/.cache/past-paper-classifier/venv/bin/python -m unittest tests.test_telegram_bot -v` — 8 tests OK
  (includes the new 0620 regression test).
- Manual: screens above driven via the fake-callback harness; `test_plan` worker check above.

## Not tested
- A live Telegram exchange on the teacher's phone (restart the bot to pick the change up).
- Building a test PDF from the bot with a narrowed topic pick (plan validated; same `run_test` path).

## Rollback
`git checkout telegram_bot.py telegram_worker.py tests/test_telegram_bot.py docs/TELEGRAM.md`
(files were untracked/uncommitted at the time of writing); no data or database change.
