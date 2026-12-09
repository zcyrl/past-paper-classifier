# Edexcel: British Student Room as the first download source

- **Date:** 2026-12-09
- **Branch / worktree:** `feature/edexcel-bsr-source` → `../Classifier-worktrees/edexcel-bsr-source`
- **Feature in FEATURES.md:** 1. Get papers

## Linked to
- `core/papers.py`: new "series pages" section (`series_links`, `pearson_to_canonical`, `plain_to_canonical`,
  `SERIES_CACHE` = `data/series_links.json`). `download()` tries the series-page link first, then the templates,
  and now logs which site served each file (`✓ file  (host)`).
- `subjects/{chem_edexcel_igcse,maths,chem_edexcel}/sources.json` + defaults in `core/edexcel_chem_igcse_papers.py`,
  `core/maths_papers.py`, `core/edexcel_chem_papers.py`: `"series_pages": {"index": "https://britishstudentroom.com/past-papers/..."}`.
- `tests/test_sources.py`: offline name-mapping tests.

## What changed
Physics & Maths Tutor misses some R papers, January/November sessions and the newest series. British Student Room
(BSR) lists one page per exam series with Pearson's original PDFs, but the file names carry the exam date
(`4ch1-1cr-que-20240518.pdf`), so a URL template cannot guess them. The downloader now reads only the series pages
a download needs, maps every PDF link to the app's own name, and caches the map. Recent series are re-read after
3 days. Three naming styles are understood: Pearson names, `Chemistry_June 2026_P1R QP.pdf` / `Chemistry_U1_QP.pdf`,
and `Questionpaper-Paper1CR-June2023.pdf`. PMT stays as the fallback, so nothing that downloaded before stops working.

Sources from the suggestion list that were **not** added, and why:
- **Pearson official:** the PDF addresses include the exam date and there is no public listing that can be read
  without their JavaScript search. A guessed address returned Pearson's 404 page.
- **Dynamic Papers:** its Edexcel pages load the papers with JavaScript, so there are no PDF links in the page.
- **ExamAnchor / PapaCambridge Edexcel:** not checked yet.
- **9CH0:** BSR lists only 2016–2022 for it, so 9CH0 stays on PMT only.

## Works
- 4CH1: `4ch1_1cr_s24_qp/ms` (June 2024 R) downloaded from BSR. PMT did not have them.
- IAL: `wch11_j24_qp/ms`, `wch14_s25_ms` downloaded. Links found for Oct/Nov 2025 and Jan 2026.
- 4MA1: `4ma1_1hr_s24_qp` downloaded. Links found for Nov 2025 and June 2026.
- Series maps built for every series asked for (e.g. 4CH1 32 series, IAL 42, 4MA1 33).

## Tested
- Automated: `tests/test_sources.py` (15 name cases across 4CH1 / 4MA1 / IAL, sources.json shape) + smoke tests: all pass.
- Manual: live downloads into a scratch folder (above).

## Not tested / known problems
- **BSR's file server (papers.britishstudentroom.com) is unreliable.** It is slow, it sometimes stops answering,
  and it refuses (HTTP 403) many of the newest descriptive-name files, for example `Chemistry_U2_QP.pdf` (Nov 2025).
  Those still come back as "missing". We do not try to get round the refusal. Download them by hand in a browser and
  drop them into the papers folder: the app recognises any name.
- A full "Download and prepare" from the app with BSR on. Only the downloader was run, from a script.
- BSR's "Modular Specification" 4CH1 pages (2025): their papers are ignored unless they map to a normal 4CH1 name.

## Rollback
`git revert <sha>`, or delete the `"series_pages"` line from a subject's `sources.json` to switch BSR off for that
subject. `data/series_links.json` is only a cache and is safe to delete.
