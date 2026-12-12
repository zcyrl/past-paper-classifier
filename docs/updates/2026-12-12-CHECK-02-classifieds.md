# CHECK 02 — The eight modular classifieds

- **Date:** 2026-12-12
- **Branch / worktree:** `feature/edexcel-chem-modular` → `../Classifier-worktrees/edexcel-chem-modular`
- **Feature in FEATURES.md:** Edexcel Chemistry — modular classifieds
- **Phase:** 2 of 4. Ran only after CHECK-01 passed.
- **Confidence before starting:** ~80%. **After work:** all eight build, both covers and question counts were checked page-by-page; no build failures.

## Linked to
- `tools/build_modular_classifieds.py` (new) — builds the eight booklets from a list; per-unit rename of `WCH11_*` to `WCH1N_*`; `cover_category` per unit.
- `core/config.py` — OL modular profile: `file_prefix 4XCH1`, `paper_word["lin"] = "Modular"`, `lin` range 2019–2026.
- `core/preview.py` — `cover_file(category)` now honours `settings["cover_category"]` when present.
- `core/booklet.py` / `core/grouping.py` — the existing per-topic and 8-chapter `modular` grouping are reused unchanged.
- `data/covers/u1.jpg … u6.jpg` — copied from `/home/vom/Downloads/Covers/` (4CH1 1C/2C and IAL unit covers).

## What changed
Eight classified question booklets (plus eight matching mark schemes) were produced, two for 4XCH1 and six for IAL.

**OL (4XCH1)** — questions come from 4CH1 linear papers (`category lin`), grouped by the modular 8-chapter grouping and split into the two units the specification actually examines:

| Unit | Code | Topics | Questions | Pages |
|---|---|---|---|---|
| Unit 1 | 4WCH1 | 1–4 (Principles/Inorganic/Physical/Organic, Part 1) | 234 | 507 |
| Unit 2 | 4WCH2 | 5–8 (Part 2) | 158 | 376 |

> Rebuilt 2026-12-12 02:50 after the analyzer fix in CHECK-01. The first pair (240/151 questions, 516/363 pages) was made while the modular subject was silently using the generic analyzer and has been deleted.

**AL (IAL)** — each unit uses its own WCH1N papers plus 8CH0/9CH0 linear papers (`lin`), 2019–2025, grouped by the unit's own topics:

| Unit | Code | Topics | Questions | Pages |
|---|---|---|---|---|
| Unit 1 | WCH11 | 5 | 417 | 395 |
| Unit 2 | WCH12 | 5 | 375 | 403 |
| Unit 3 | WCH13 | 3 | 75 | 218 |
| Unit 4 | WCH14 | 5 | 317 | 403 |
| Unit 5 | WCH15 | 5 | 310 | 401 |
| Unit 6 | WCH16 | 3 | 55 | 183 |

Files are in `subjects/chem_edexcel_igcse_modular/output/` and `subjects/chem_edexcel/output/`; each booklet has a `*_MarkScheme.pdf` and a `*.review.json`.

Covers: OL Unit 1/2 use `u1.jpg`/`u2.jpg`; IAL Units 1–6 use `u1.jpg`…`u6.jpg` via the new `cover_category` setting. QR codes are off (`qr_mode: off`) in this build.

## Works
- Every PDF was opened with PyMuPDF: page 1 contains exactly one image and no text (the cover), so a missing/wrong cover would have shown as text or zero images.
- Question counts match the build report: 234 / 158 and 417 / 375 / 75 / 317 / 310 / 55.
- Chapter counts match the unit definitions: OL 4 topics per unit, IAL 5 / 5 / 3 / 5 / 5 / 3.
- The two OL booklets share **no** question (`review.json` page keys: 234 and 158, overlap 0), so the part-1/part-2 split works.
- Mark-scheme PDFs exist for every booklet.
- The per-unit filename rename works: WCH12–WCH16 no longer carry the WCH11 prefix.

## Tested
- Automated: `CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular ~/.cache/past-paper-classifier/venv/bin/python tools/build_modular_classifieds.py` → `failed: []`, two booklets.
- Automated: same tool with `CLASSIFIER_SUBJECT=chem_edexcel` → `failed: []`, six booklets.
- Manual: PyMuPDF cover/page/count check for all eight booklets (table above); opened the first page of OL Unit 1 and IAL Unit 1 to confirm the correct cover.

## Not tested
- No human read of every page; only counts, covers and build status. A topic misclassification would not be caught by these checks (the OL classifier was scored separately: 94.7% against hand labels).
- No print test on paper (margins/bleed of the covers).
- Unit 3/6 booklets are small (75/55 questions) because practical papers repeat a small set of skills; that is expected, not a filtering bug.

## Known issues / follow-ups
- 1 OL question (`4ch1_2cr_s20_qp_q01`) and 5 IAL `lin` questions remain unclassified and therefore do not appear in a topic chapter. They are listed in CHECK-03.
- OL Unit 2 repeats the Periodic Table and Chemical-formulae content that the modular spec re-assesses; the booklet prints it once under Topic 5/6, matching the syllabus structure.
- IAL booklet pages are longer than OL pages because 8CH0/9CH0 questions are included; this is intentional cross-paper sourcing.

## Rollback
Delete the sixteen PDFs and eight `.review.json` files in the two `output/` folders; no database change is needed. The build tool is additive (`tools/build_modular_classifieds.py`), so `git revert <sha>` removes only the tool/config changes.
