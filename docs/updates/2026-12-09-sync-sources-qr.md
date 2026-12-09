# QR codes follow the real download source · 4CH1 calendar fix

- **Date:** 2026-12-09
- **Branch / worktree:** `feature/sync-sources-qr` → `../Classifier-worktrees/sync-sources-qr`
- **Feature in FEATURES.md:** 1. Get papers, 3. Build booklet (QR codes)

## Linked to
- `core/papers.py`: `SOURCES_USED` (`data/download_sources.json`), `remember_source`, `known_series_url`,
  `online_url` (new order). `download()` calls `remember_source` for every file it saves.
- `core/qr.py` `online_ms_url`: unchanged logic, now gets the real address via `online_url`.
- `core/edexcel_chem_igcse_papers.py` `_series_exists`: November from 2020 (was 2021 and 2024+ only).
- `tools/find_sources.py`: fills in `download_sources.json` for papers downloaded before this change.
- `tests/test_sources.py` `QrLinkSource`.

## What changed
QR codes (and "open online" links) used the **first download template** for every paper. For Edexcel that's always
Physics & Maths Tutor, even for a paper that came from British Student Room or that PMT doesn't have, which gives a
dead link. Now every download writes down where the file really came from, and `online_url` uses, in order:
the recorded address → a known BSR series-page link → the first template (last resort).

4CH1: the series calendar skipped November 2020 and November 2023, but both series exist (BSR lists them).
They are now asked for.

## Works
- 4CH1: `tools/find_sources.py --subject chem_edexcel_igcse --only-ms` → 44 of 44 mark schemes found online.
  All are on PMT, each checked to return a real PDF and recorded. So 4CH1 QR codes were already correct, and
  future non-PMT papers will be correct too.
- 4CH1 "Download and prepare" 2019–2026 through the app: 152 wanted, 88 already there, 64 tried.

## Tested
- Automated: 9 tests pass, including `QrLinkSource` (guess → BSR link → real source order).
- Manual: the 4CH1 run above, on the real data.

## Not tested / known problems
- **No new 4CH1 papers came down.** BSR's file server now answers 403 to automated downloads from this computer
  (it served files earlier the same day; its main site still works). PMT doesn't have the missing ones. The app does
  not try to get round the block. Download these in a browser from the BSR series pages and drop them into
  `subjects/chem_edexcel_igcse/data/papers/` (any name works), then press "Prepare them" on Get papers:
  June 2026 (1C, 1CR, 2C, 2CR), Nov 2023 (1C, 2C), Nov 2024 (1C, 2C), Nov 2025 (1C, 2C), each with its mark scheme.
  Nov 2020 is listed on BSR but its page wasn't read.
- `find_sources.py` on IAL / 9CH0 / 4MA1: started, then stopped on request (focus on 4CH1).
- Booklets built before this change keep their old QR links until rebuilt.

## The "only ~400 questions" question
The library counts **numbered questions** (Q1, Q2 …), not parts. 4CH1 Paper 1 has 10–12 numbered questions and
Paper 2 has 6–8, each with parts (a), (b), (c)… worth 5–15 marks. 44 papers ≈ 393 questions, checked paper by
paper in the database. With the 10 missing papers above, the 2019–2026 total is about 480.

## Rollback
`git revert <sha>`. `data/download_sources.json` is only a record and is safe to delete.
