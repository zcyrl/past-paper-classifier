# Keep the scroll position when a screen redraws

- **Date:** 2026-12-09
- **Branch / worktree:** `feature/keep-scroll-on-select` → `../Classifier-worktrees/keep-scroll-on-select`
- **Feature in FEATURES.md:** Studio shell (affects Create a test, Build, Topics, Review)

## Linked to
- `static/studio/studio.js`: new block "KEEP SCROLL POSITION ON REDRAW" just above Boot: `scrollKeyedBoxes`,
  `snapshotScroll`, `restoreScroll`, `keepScrollOnRedraw` (wraps `#view.innerHTML`).
- Triggered by every `render<Screen>()`. The reported case: `toggleTestTopic` → `refreshTestPlan` → `renderTest` (twice).
- `tests/scroll_check.js`: the browser check used below (inject into the page, read `document.title`).

## The bug
On Create a test, clicking a topic deep in the topic list jumped the list back to the top. Each click calls
`refreshTestPlan()`, which redraws the whole screen twice: once with "checking…", once with the result. Each redraw
replaces `#view`'s HTML, so the topic list (`#test-topic-groups`, its own scroll box) is a brand-new element that
starts at scroll 0. The short "checking…" version could also pull the page itself up.

## The fix
One wrapper around `#view.innerHTML`, so every screen gets it without changing each render function. Before the
HTML is replaced, it records the page's scroll and the scroll of every inner scroll box. Boxes are keyed by `id`,
or by tag + class + position when they have no id. After the new HTML is in, it puts them back, and once more on
the next frame after pictures load. It only does this when the screen (the `#/subject/page` address) is the same.
Opening a different screen still starts at the top.

## Works
- 9700 Create a test: scroll the topic list to 300 px, click a topic, wait for both redraws.
  Before: 300 → **0**. After: 300 → **300**. Headless Chromium, real API data.

## Tested
- Automated: smoke + source tests pass. `node --check` passes.
- Manual: the browser check above (`tests/scroll_check.js` through a small proxy that serves the worktree's UI and
  the running Studio's API).

## Not tested
- Inside the PyQt6 window (same Chromium engine, expected to behave the same).
- Screens where the list itself changes length between redraws (e.g. after a filter). The box is restored by
  position, so it may land on a nearby row.
- Open/closed state of folding sections (`<details>`) is still reset by redraws. That's a separate issue if it bothers you.

## Rollback
`git revert <sha>`. Only UI code, no data.
