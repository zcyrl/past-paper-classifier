# Test maker: strict chapters, exact difficulty levels, exact marks, no unclassified

- **Date:** 2026-12-17
- **Files:** `core/exam_rules.py`, `core/difficulty.py`, `core/subject_algo.py`, `telegram_bot.py`, `telegram_worker.py`, `studio_worker.py`, `subjects/*/topics.json`

## What changed
- **Exact marks:** marks-mode picking now uses 0/1 subset-sum dynamic programming (group-balanced)
  instead of a greedy loop that could stop at 59 when 60 was requested. If a total is mathematically
  impossible from the available pool, the preview says so and gives the closest achievable total.
- **Strict difficulty levels:** every level (`easy`, `medium`, `hard`, `very_hard`) is now a strict band
  filter, not a soft hint. Bands are calibrated per paper-category across the full usable pool
  (Easy 30% / Medium 40% / Hard 20% / Very Hard top 10%), so every picked question in a level matches
  that level. If a pool has too few marks at a level, validation says so instead of silently mixing bands.
- **Strict chapter precision:** part-by-part verification is stricter (lower noise floor, catches strong
  co-dominant foreign topics, better chemistry bonding rules); questions using syllabus-removed content
  are kept out of tests. E.g. `0620_s22_qp_41_q03` is rejected for an Acids-only test but allowed when
  its bonding and acids parts are both in the selected topics.
- **Unclassified:** classified real questions in 9700, 9701, 9CH0 and YCH11; deleted unusable
  extraction fragments (9701 PAE) and pre-2024 removed-syllabus 9990 questions. All subject DBs now
  have zero Unclassified questions.
- **Other options:** Edexcel IAL / Modular tests now include borrowed `lin` questions (4XCH1 tests were
  empty before); Telegram's Full/Half paper button uses the real question count when counting
  structured papers in questions; suggested minutes handles questions-mode structured papers.

## Tests
- `python -m unittest discover -s tests -v` (42 tests OK).
- Verified across 9 subjects with papers: all difficulty bands exact, strict scope 0 out-of-scope picks,
  exact mark totals where achievable, and a built 0620 test PDF with 24 questions / 60 marks.
