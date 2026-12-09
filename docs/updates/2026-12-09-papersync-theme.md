# Paper Sync theme (match the Past Paper Tracker)

- **Date:** 2026-12-09
- **Branch / worktree:** `feature/papersync-theme` → `../Classifier-worktrees/papersync-theme`
- **Feature in FEATURES.md:** Studio shell and home screen, and the Legacy Streamlit UI
- **Replaces:** [2026-12-09 exam-paper redesign](2026-12-09-exam-paper-redesign.md), which the user turned down

## Linked to
- Reference: `~/Projects/Past paper Tracker/src/index.css` (tokens), `src/components/Sidebar.tsx` (rail),
  `src/components/Logo.tsx` (logo tile).
- `static/studio/studio.css`: rewritten with the tracker's palette, light and dark. Same class names as before, so
  `studio.js` markup keeps working. Fonts section: Anthropic Serif/Sans with open-licence fallbacks.
- `static/studio/studio.js`: `renderHub` (each board + level is a rounded `.paper-group` panel, counts without
  brackets), `renderA4SheetHtml` accent `#8a6242`.
- `static/studio/index.html`: orange squircle logo, the same shape as the Paper Sync mark but with question lines
  in place of the sync loop.
- `.streamlit/config.toml`, `app.py`, `hub.py`: legacy pages use the same palette and fonts.
- `.gitignore`: `static/fonts/Anthropic*.ttf` (licence). `tests/test_smoke.py`: Anthropic fonts are allowed as
  optional, and the open fallbacks must stay in the font stacks.

## What changed
The Studio now looks like the user's Past Paper Tracker (Paper Sync). The palette is warm cream and mocha brown,
with an espresso dark mode. Reading text and headings are serif; buttons and labels are sans. The rail shows the
paper code in a small chip, and the selected item gets a soft mocha fill. Buttons are mocha with 8px corners and
cards have 14px corners. The orange logo tile follows Paper Sync's. The home-screen layout from the previous update
stays: subjects grouped by board and level, each row with code, stats, links, action and question count.

## Works
- Home (light + dark) and Build, checked by screenshot in headless Chromium at 1440×900, through a local proxy
  that served this worktree's static files and the running Studio's API.

## Tested
- Automated: `python -m unittest discover -s tests`: 6 tests pass.
- Manual: compared the screenshots against the tracker's landing page and `src/index.css` values.

## Not tested
- PyQt6 desktop window. Windows/macOS.
- A fresh clone **without** the Anthropic fonts. The fallback should be Source Serif 4 + Atkinson Hyperlegible, but nobody has looked at it.
- Topics, Review triage, Create a test, History after the restyle.
- Legacy Streamlit pages with the new font lists (quoted names, following the Streamlit docs).

## Rollback
`git revert <sha>` brings back the exam-paper look. Nothing in the data changes. The Anthropic font files in
`static/fonts/` are untracked, so a revert leaves them where they are.
