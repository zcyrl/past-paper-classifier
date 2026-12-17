# PLAN (not started) — Edexcel Chemistry: Linear vs Modular split
Planned 2026-12-11, work starts 2026-12-12. Nothing has been changed yet.

## Goal
- Existing Edexcel Chemistry OL + AL → label as **Linear**.
- Add 2 new sections: **Edexcel Chemistry OL (Modular)** and **Edexcel Chemistry AL (Modular)**.

## What exists today (from core/subjects.py)
| key | code | level | port | folder |
|---|---|---|---|---|
| chem_edexcel_igcse | 4CH1 | International GCSE (OL) | 8511 | subjects/chem_edexcel_igcse |
| chem_edexcel | YCH11 / WCH1x | IAL AS & A Level (**already modular**) | 8509 | subjects/chem_edexcel |
| chem_edexcel_linear | 9CH0 / 8CH0 | AS & A Level (linear) | 8510 | subjects/chem_edexcel_linear |

## Confirmed by user (2026-12-11)
- AL Modular = YCH11 IAL (`chem_edexcel`) — ALREADY EXISTS, units WCH11–WCH16. Only add a "Modular" label.
- AL Linear = 9CH0 (`chem_edexcel_linear`) — already exists. Only add a "Linear" label.
- So the only NEW section is the **OL Modular** one.

## ⚠ Decide FIRST tomorrow (check syllabus in Google Drive)
1. OL: 4CH1 is linear → label it "Linear". OL Modular = **4XCH1** (confirmed by user).
   New subject key suggestion: `chem_edexcel_igcse_modular`, code "4XCH1", port 8512.
   Get the 4XCH1 spec PDF from Drive → `syllabuses/4XCH1_edexcel_igcse_chemistry_modular_specification.pdf`.
   → Get exact spec codes, unit/paper codes, and series dates for each new section.

## Steps (follow feature-update workflow: worktree + update note + FEATURES.md row)
1. Make worktree in `../Classifier-worktrees/edexcel-chem-modular`.
2. `core/subjects.py` — set `level`/name labels to include "Linear" on existing entries;
   add new entries (new key, code, port 8512/8513, folder, syllabus path, `pair`).
3. Create folders by copying structure of the closest existing subject:
   - `subjects/<new_ol_modular>/` only (copy layout of `subjects/chem_edexcel_igcse/`: sources.json, data/;
     use `subjects/chem_edexcel/` + `core/edexcel_chem_papers.py` as the unit-based model)
4. Paper definitions — model on:
   - `core/edexcel_chem_papers.py` (modular/IAL style)
   - `core/edexcel_chem_linear_papers.py` (linear style)
   Wire new ones in `core/papers.py`.
5. Check other Edexcel touchpoints: `core/config.py`, `core/exam_rules.py`, `core/thresholds.py`,
   `core/difficulty.py`, `core/extract.py`, `core/desktop.py`, `hub.py`, `launch.py`, `app.py`, `studio.py`.
6. Put spec PDFs in `syllabuses/` (from Drive).
7. Add update note in `docs/updates/` + row in `FEATURES.md`. Delete this PLAN file when done.
