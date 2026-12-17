# Test maker: min/max marks per question with safe top-level part cutting

- **Date:** 2026-12-17
- **Files:** `core/cut.py`, `core/exam_rules.py`, `core/difficulty.py`, `core/exam_pdf.py`, `core/booklet.py`,
  `telegram_bot.py`, `telegram_worker.py`, `studio_worker.py`, `static/studio/studio.js`, `app_pages/test.py`

## What changed
- New **Min marks / Q** and **Max marks / Q** selectors in the Studio, Telegram bot (Options → Min/Max marks/Q)
  and legacy Streamlit test page.
- Whole structured questions inside the range are kept whole. Questions above the max are cut into
  **prefix bundles of top-level parts** `(a)..j` (`(i)/(ii)` sub-parts stay inside their parent part) with the
  shared question stem/header copied into every cut. Both question-paper and mark-scheme PDFs are cropped by
  exact text-position rectangles.
- Cutting is conservative: only consecutive parts starting from `(a)` are automatic (so no skipped earlier
  context can be missing); part marks must add to the printed question total; PDF labels in QP and MS must
  match the parsed part labels; a bundle is rejected if it references a letter outside the bundle or a
  numbered figure/table missing from the header/bundle. Questions that fail checks are simply not offered.
- MCQs are fixed at 1 mark and never altered; they are excluded when 1 is outside the range, with a clear
  error message on an MCQ paper.
- When a min/max range is active, tests that cannot be filled inside the range (not enough questions/marks,
  or exact total impossible) are **blocked with an error** instead of silently shortening.
- Cut questions never duplicate a parent question in one test; `avoid_used` also treats a cut's original
  parent as used. Mark scheme summary and source lines show `Question 2 (a-b)` for cut parts.

## Verified
- 0620 P4, strict, 3 topics, Medium, range 3–6 marks, 40 marks requested: built 8 questions / 40 marks,
  all parts prefix-safe, unique parents, PDF and MS crops readable.
- 0620 P2+P4 with range 3–6 blocks with a clear Paper 2 MCQ error; impossible range fill blocks with the
  closest achievable total.
- Cutting also works on 9701, 4CH1, 9CH0/YCH11 borrowed questions, 9700 and 9990 structured papers.
