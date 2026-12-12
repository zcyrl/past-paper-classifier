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
| Unit 1 | 4WCH1 | 1–4 (Principles/Inorganic/Physical/Organic, Part 1) | 234 | 511 |
| Unit 2 | 4WCH2 | 5–8 (Part 2) | 158 | 380 |

> Rebuilt 2026-12-12 04:24 with QR codes. The pre-QR pair (507/376 pages) is superseded.

**AL (IAL)** — each unit uses its own WCH1N papers plus 8CH0/9CH0 linear papers (`lin`), 2019–2025, grouped by the unit's own topics:

| Unit | Code | Topics | Questions | Pages |
|---|---|---|---|---|
| Unit 1 | WCH11 | 5 | 417 | 427 |
| Unit 2 | WCH12 | 5 | 375 | 427 |
| Unit 3 | WCH13 | 3 | 75 | 220 |
| Unit 4 | WCH14 | 5 | 317 | 424 |
| Unit 5 | WCH15 | 5 | 310 | 422 |
| Unit 6 | WCH16 | 3 | 55 | 183 |

Files are in `subjects/chem_edexcel_igcse_modular/output/` and `subjects/chem_edexcel/output/`; each booklet has a `*_MarkScheme.pdf` and a `*.review.json`.

Covers: OL Unit 1/2 use `u1.jpg`/`u2.jpg`; IAL Units 1–6 use `u1.jpg`…`u6.jpg` via the new `cover_category` setting. The six IAL covers were checked against `/home/vom/Downloads/Covers/Edexcel IAL WCH11…WCH16 Unit * Classified Cover.jpeg`; every stored `uN.jpg` is byte-identical (md5) to its WCH1N artwork, and the two OL covers likewise match the 4WCH1/4WCH2 artwork.

**QR codes are on.** `qr_mode: "online"` in `tools/build_modular_classifieds.py`: every question label carries a 58 pt QR that opens that question's own mark-scheme PDF at the right page (`…MS.pdf#page=N`). No image hosting is needed. For the OL modular subject the 4CH1 `download_sources.json` was copied into `subjects/chem_edexcel_igcse_modular/data/`, so QR targets are the exact PMT files the questions came from; IAL uses its own `download_sources.json`, then the stored British Student Room series links, then the PMT URL template.

## Works
- Every PDF was opened with PyMuPDF: page 1 contains exactly one image and no text (the cover), so a missing/wrong cover would have shown as text or zero images.
- Question counts match the build report: 234 / 158 and 417 / 375 / 75 / 317 / 310 / 55.
- Chapter counts match the unit definitions: OL 4 topics per unit, IAL 5 / 5 / 3 / 5 / 5 / 3.
- The two OL booklets share **no** question (`review.json` page keys: 234 and 158, overlap 0), so the part-1/part-2 split works.
- Mark-scheme PDFs exist for every booklet.
- The per-unit filename rename works: WCH12–WCH16 no longer carry the WCH11 prefix.
- QR: caption appears once per question (234/158 and 417/375/75/317/310/55 captions, equal to the question counts). `zbarimg` decoded sample pages from both OL booklets and from WCH11/WCH12/WCH14/WCH16; each decoded URL names the correct paper, session and `#page`. Two decoded OL targets returned HTTP 200.
- Covers: md5 of every stored `uN.jpg` equals the corresponding artwork file in `/home/vom/Downloads/Covers/` (WCH11–WCH16 and 4WCH1/4WCH2).

## Tested
- Automated: `CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular ~/.cache/past-paper-classifier/venv/bin/python tools/build_modular_classifieds.py` → `failed: []`, two booklets.
- Automated: same tool with `CLASSIFIER_SUBJECT=chem_edexcel` → `failed: []`, six booklets.
- Manual: PyMuPDF cover/page/count check for all eight booklets (table above); opened the first page of OL Unit 1 and IAL Unit 1 to confirm the correct cover.
- Manual: scanned QR samples with `zbarimg` at 200–220 dpi (see Works).

## Not tested
- No human read of every page; only counts, covers and build status. A topic misclassification would not be caught by these checks (the OL classifier was scored separately: 94.7% against hand labels).
- No print test on paper (margins/bleed of the covers).
- Unit 3/6 booklets are small (75/55 questions) because practical papers repeat a small set of skills; that is expected, not a filtering bug.

## Known issues / follow-ups
- 1 OL question (`4ch1_2cr_s20_qp_q01`) and 5 IAL `lin` questions remain unclassified and therefore do not appear in a topic chapter. They are listed in CHECK-03.
- OL Unit 2 repeats the Periodic Table and Chemical-formulae content that the modular spec re-assesses; the booklet prints it once under Topic 5/6, matching the syllabus structure.
- IAL booklet pages are longer than OL pages because 8CH0/9CH0 questions are included; this is intentional cross-paper sourcing.
- QR targets are external files at PMT / British Student Room. If a source moves or the site changes its URL, that QR will stop opening the mark scheme even though the printed booklet is unchanged. The QR is a convenience: the mark scheme booklet is still supplied beside every classified.

## Rollback
Delete the sixteen PDFs and eight `.review.json` files in the two `output/` folders; no database change is needed. The build tool is additive (`tools/build_modular_classifieds.py`), so `git revert <sha>` removes only the tool/config changes.
