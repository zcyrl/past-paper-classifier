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
- `tools/apply_question_fixes.py` + `docs/fixes/2026-12-12-4xch1-classified-fixes.json` — the hand-checked primary/`Also needs` corrections for the 4XCH1 review.
- `tools/audit_4xch1_classifieds.py` — repeatable guard for the 4XCH1 review findings.
- `tools/make_ms_covers.py` — generates `uN_ms.jpg` mark-scheme cover variants.
- `core/booklet.py` — session/crop/chrome assertions and separate mark-scheme cover image.

## What changed
Eight classified question booklets (plus eight matching mark schemes) were produced, two for 4XCH1 and six for IAL.

**OL (4XCH1)** — questions come from 4CH1 linear papers (`category lin`), grouped by the modular 8-chapter grouping and split into the two units the specification actually examines:

| Unit | Code | Topics | Questions | Pages |
|---|---|---|---|---|
| Unit 1 | 4WCH1 | 1–4 (Principles/Inorganic/Physical/Organic, Part 1) | 230 | 497 |
| Unit 2 | 4WCH2 | 5–8 (Part 2) | 163 | 395 |

> Rebuilt 2026-12-12 05:01 after the classifieds fix specification. The pre-fix QR pair (234/158 questions, 511/380 pages) is superseded.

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

Covers: OL Unit 1/2 use `u1.jpg`/`u2.jpg`; IAL Units 1–6 use `u1.jpg`…`u6.jpg` via the new `cover_category` setting. The six IAL covers were checked against `/home/vom/Downloads/Covers/Edexcel IAL WCH11…WCH16 Unit * Classified Cover.jpeg`; every stored `uN.jpg` is byte-identical (md5) to its WCH1N artwork, and the two OL covers likewise match the 4WCH1/4WCH2 artwork. The OL mark-scheme covers use generated `u1_ms.jpg`/`u2_ms.jpg` variants that read **UNIT 1 MARK SCHEME** / **UNIT 2 MARK SCHEME** (see fix round below).

**QR codes are on.** `qr_mode: "online"` in `tools/build_modular_classifieds.py`: every question label carries a 58 pt QR that opens that question's own mark-scheme PDF at the right page (`…MS.pdf#page=N`). No image hosting is needed. For the OL modular subject the 4CH1 `download_sources.json` was copied into `subjects/chem_edexcel_igcse_modular/data/`, so QR targets are the exact PMT files the questions came from; IAL uses its own `download_sources.json`, then the stored British Student Room series links, then the PMT URL template.

## Fix round — 4XCH1 classifieds (2026-12-12)

Applied `/home/vom/Downloads/4xch1_classifieds_fix_specification.md` to both OL booklets (question paper and mark scheme).

**Session labels.** `j` was falling through to the raw code because the modular profile only named `s` and `w`. It now maps to **January** (`core/config.py`), so `January 2020`, `January 2021`, `January 2022` and `January 2023` print in both QP and MS. `core/booklet.py` refuses to build if any question's session code has no display name, so `j YYYY` cannot return silently.

**Unit boundaries and `Also needs`.** Four bonding-majority questions moved from Unit 1 Chapter 1 to Unit 2 Chapter 5, one more was caught in the audit, and the previously unclassified question was placed:

| Question | Before | After |
|---|---|---|
| Unit 1 Q25 — May/June 2025 2C(R) Q5 | Unit 1 Ch1, `States of matter`, also `Extraction` | Unit 2 Ch5, `Metallic bonding`, also `Ionic bonding`, `Extraction and uses of metals` |
| Unit 1 Q4 — May/June 2020 1C(R) Q9 | Unit 1 Ch1, `States of matter`, also `Acids…` | Unit 2 Ch5, `Covalent bonding`, also `Acids, bases and salt preparations` |
| Unit 1 — May/June 2025 2C Q3 | Unit 1 Ch1, `Atomic structure`, also `Ionic`, `Electrolysis` | Unit 2 Ch5, `Ionic bonding`, also `Atomic structure` |
| Unit 1 — May/June 2024 1C Q4 | Unit 1 Ch1, `Chemical formulae…`, also `Alcohols` | Unit 2 Ch5, `Ionic bonding`, also `Chemical formulae…` |
| Unit 1 — May/June 2024 1C(R) Q9 | Unit 1 Ch1, `The Periodic Table` | Unit 2 Ch5, `Ionic bonding`, also `Covalent bonding`, `The Periodic Table` |
| Unit 1 Q41 — May/June 2022 1C(R) Q10 | no bonding tag | `Also needs` now includes Ch5 (`Ionic bonding`, `Covalent bonding`) |
| `4ch1_2cr_s20_qp_q01` — June 2020 2C(R) Q1 | Unclassified | Unit 1 Ch1, `Elements, compounds and mixtures` |

The hallucinated tags were removed: `Crude oil` from Unit 1 Q10 and from two other unlabelled questions, `Reversible reactions and equilibria` from Unit 1 Q15, and `Alcohols` from Unit 2 Q9 plus three other questions. A new audit (`tools/audit_4xch1_classifieds.py`) fails if an organic tag has no organic species or if any of these moves is undone.

**Mark-scheme crops and QP chrome.** `core/booklet.py` now refuses a mark-scheme crop that contains another question's `Total for Question` row or starts with another top-level question number. It also scans the finished QP for the Pearson rubric box, `DO NOT WRITE IN THIS AREA` strips and `*P…*` barcodes. The named bleeds/overlaps in the specification do not reproduce in this build; the assertions guarantee they stay out.

Full rebuild: **Unit 1 = 230 questions / 497 pages**, **Unit 2 = 163 questions / 395 pages** (393 total). Chapter counts: U1 `103 + 55 + 33 + 39`, U2 `49 + 51 + 36 + 27`, identical in QP and MS.

## Works
- Every PDF was opened with PyMuPDF: page 1 contains exactly one image and no text (the cover), so a missing/wrong cover would have shown as text or zero images.
- Question counts match the build report: 230 / 163 and 417 / 375 / 75 / 317 / 310 / 55.
- Chapter counts match the unit definitions: OL `103 + 55 + 33 + 39` and `49 + 51 + 36 + 27`, IAL 5 / 5 / 3 / 5 / 5 / 3.
- The two OL booklets share **no** question (`review.json` page keys: 230 and 163, overlap 0), so the part-1/part-2 split works.
- Mark-scheme PDFs exist for every booklet; `ms_missing = 0`.
- The per-unit filename rename works: WCH12–WCH16 no longer carry the WCH11 prefix.
- QR: caption appears once per question (230/163 and 417/375/75/317/310/55 captions, equal to the question counts). `zbarimg` decoded sample pages from both OL booklets and from WCH11/WCH12/WCH14/WCH16; each decoded URL names the correct paper, session and `#page`. Two decoded OL targets returned HTTP 200.
- Covers: md5 of every stored `uN.jpg` equals the corresponding artwork file in `/home/vom/Downloads/Covers/` (WCH11–WCH16 and 4WCH1/4WCH2). The generated OL `uN_ms.jpg` covers render **UNIT N MARK SCHEME** on page 1 of each mark scheme.
- QP chrome: 0 hits for `some questions must be answered with a cross in a box`, `DO NOT WRITE IN THIS AREA` and `*P…*` barcodes across both OL QPs.
- Session labels: 0 hits for `\bj\s+20\d{2}\b` across all four OL PDFs.
- Mark-scheme crops: 0 pages whose text contains a `Total for Question M` row for a different question, and 0 crops starting with a foreign top-level number.

## Tested
- Automated: `CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular ~/.cache/past-paper-classifier/venv/bin/python tools/build_modular_classifieds.py` → `failed: []`, two booklets.
- Automated: same tool with `CLASSIFIER_SUBJECT=chem_edexcel` → `failed: []`, six booklets.
- Automated: `tools/audit_4xch1_classifieds.py` → 393 questions, 0 unclassified, sessions/organic tags/moves verified.
- Automated: `python -m unittest discover -s tests` → 29 tests OK.
- Manual: PyMuPDF cover/page/count check for all eight booklets (table above); opened the first page of OL Unit 1 and IAL Unit 1 to confirm the correct cover, and the OL mark-scheme covers to confirm `UNIT N MARK SCHEME`.
- Manual: opened the January 2022 question header, the Unit 2 Q25 page, Unit 1 Q41's `Also needs` strip and Unit 2 Q9's label; all four show the fixed state.
- Manual: scanned QR samples with `zbarimg` at 200–220 dpi (see Works).

## Not tested
- No human read of every page; only counts, covers and build status. A topic misclassification would not be caught by these checks (the OL classifier was scored separately: 94.7% against hand labels).
- No print test on paper (margins/bleed of the covers).
- Unit 3/6 booklets are small (75/55 questions) because practical papers repeat a small set of skills; that is expected, not a filtering bug.

## Known issues / follow-ups
- 5 IAL `lin` questions remain unclassified and therefore do not appear in a topic chapter. They are listed in CHECK-03. The OL set is now 393/393.
- OL Unit 2 repeats the Periodic Table and Chemical-formulae content that the modular spec re-assesses; the booklet prints it once under Topic 5/6, matching the syllabus structure.
- IAL booklet pages are longer than OL pages because 8CH0/9CH0 questions are included; this is intentional cross-paper sourcing.
- QR targets are external files at PMT / British Student Room. If a source moves or the site changes its URL, that QR will stop opening the mark scheme even though the printed booklet is unchanged. The QR is a convenience: the mark scheme booklet is still supplied beside every classified.

## Round 2 — Drive sync, mark-scheme crop bleeds, QP page furniture (2026-12-12)

The first upload left one stale file on the Drive remote: `4XCH1 Unit 1 (4WCH1) Classified.pdf` kept its 04:35 build (21,511,074 bytes) even though the rclone mount showed the new one. All four files are now written with `rclone copyto` (not through the FUSE mount) and checked by remote md5.

**Mark-scheme crops.** `core/extract.py` now treats a continuation-page header carrying only `Answer / Notes / Marks` as a table header (it used to require the word `Question`), never starts a continuation crop inside that header, and drops crops that contain nothing but a header rule or less than 8 pt of content. `tools/rebuild_ms_segs.py` re-cut the stored crops from the source PDFs: 49 of 393 changed. The old Unit 2 Q12 page no longer ends with a detached `Question | Answer | Notes | Marks` row, and the named bleed pages now end at their own `Total` row.

**QP page furniture.** `core/booklet.py` redacts the Pearson cross-in-a-box rubric, `DO NOT WRITE IN THIS AREA` strips (including rotated margins), `Answer ALL questions.` header text and `*P…*` barcodes on the source page before a crop is composited. Redacting a live page breaks PyMuPDF's `show_pdf_page`, so a page that needs scrubbing is saved to a temporary copy and reopened; pages with nothing to remove are untouched. The finished QPs still have 0 hits for every forbidden pattern.

**Build gate.** `tools/verify_4xch1_pdfs.py` scans all pages of all four PDFs and prints `ALL CHECKS PASSED — safe to upload all 4 PDFs to Drive.` A mark-scheme page is checked against its own label (`Qn Mark scheme … Question m`): every `Total for Question` row and every top-level answer row must belong to source question `m`, and a table header may not appear after a Total. The mark-scheme cover check reads the invisible `MARK SCHEME` text layer added to the picture covers.

The gate in the round-2 specification bans four literal strings (`4 a M1 (a compound containing…`, `2 (a) A substance S…`, `5 (a) M1 butane…`, `9 (a) (i) M1 two shared pairs…`) on every mark-scheme page. In this build those strings are the genuine first answer rows of the pages they appear on — U1 p.36 (source Q2), p.307 (Q4), p.314 (Q5), U2 p.261 (Q9) — not bleeds, so a literal global ban cannot pass on a correct booklet. The structural check above replaces it: it fails only when the row belongs to a different question than the page's label.

Rebuild: `Unit 1 = 230 questions / 497 QP / 327 MS`, `Unit 2 = 163 / 395 / 262`; chapter counts unchanged (`103/55/33/39`, `49/51/36/27`), QP and MS page maps still 1-to-1. QR samples decode, both targets return HTTP 200, and the 29 unit tests pass.

## Rollback
Delete the sixteen PDFs and eight `.review.json` files in the two `output/` folders; no database change is needed. The build tool is additive (`tools/build_modular_classifieds.py`), so `git revert <sha>` removes only the tool/config changes.

## Round 3 — IAL fix specification, gates 5–10 (2026-12-12)

Applied `/home/vom/Downloads/ych11_ial_complete_fix_specification.md` Part 2 to the six IAL unit booklets. The rebuilt set passes all six classifieds gates with **zero failures** (`tools/verify_ial_pdfs.py` → `ALL GATES PASSED`).

**Mark-scheme covers (Gate 5).** `tools/make_ms_covers.py` now repaints the last title line of each `uN.jpg` artwork to `UNIT N MARK SCHEME`, so all six covers read **MARK SCHEME** (an invisible text layer carries the same words) and none read `CLASSIFIED`. Zero `Paper W` and zero `Variant CH1` banners remain in the 12 PDFs.

**Mark-scheme sub-parts (Gate 6).** The segmenter in `core/extract.py` was rewritten: a continuation header carrying only `Answer / Notes / Marks` is a table header, a crop never starts inside that header, and empty/rule-only crops are dropped. `tools/rebuild_ms_segs.py` re-cut the stored crops. The new `tools/audit_ial_subparts.py` extracts the sub-part labels `(a)…(i)(ii)…` from every QP crop and compares them with the MS crop: **1,553 questions, 0 empty crops, 0 label mismatches, 0 foreign-question labels** (8 informational QP-vs-source gaps that exist in Pearson's own MS). This includes the WCH16 June 2021 Q1/Q2 and Jan 2021 Q2 pages named in the specification.

**Page furniture (Gate 7).** `core/booklet.py` now also redacts `use this space for rough working`, `TOTAL FOR PAPER/SECTION` rows (including phrases split across two text blocks, e.g. `…(Total` / `for Section B = 50 marks)`), `*P…*` barcodes and `Computer/Graduate/Expert/Clerical` margin tokens. All 12 PDFs scan clean on every forbidden pattern.

**Headers and layout (Gate 8).** The IAL header/footer is compact — `IAL Chemistry · Unit N (WCH1N) · Classified` / `· Mark Scheme` — so no header is truncated. Long chapter titles on divider pages now wrap at the largest size that fits (the WCH12 `Organic Chemistry: Halogenoalkanes, Alcohols and Spectra` divider was clipping the right margin). Every text span on every page except the cover sits inside the margins, and every footer clears the right margin without overlap.

**Counts and contents (Gate 9).** QP count == MS count == database count for every unit: **WCH11 419, WCH12 375, WCH13 75, WCH14 318, WCH15 311, WCH16 55 — 1,553 questions** in total. The specification's snapshot (417/375/75/317/310/55 = 1,549) predates the recovered questions: `wch11_w20` Q1–Q2 (+2), `wch14_j25` Q3 (+1), `wch15_j25` Q17 (+1). WCH16 Oct 2023 has no published mark scheme, so its 5 questions are marked removed and are not printed, which is why WCH16 stays at 55. Every contents entry lands on its divider page.

**Reclassifications (Gate 10).** All nine WCH11/WCH12 questions from the specification plus the three WCH12 kinetic/redox ones now sit in the corrected chapter in **both** the QP and the MS (checked through the build's page map). The five unclassified `lin` questions were resolved, so the database has zero unclassified questions.

**4XCH1 unchanged.** The scrub and divider changes are shared with the OL booklets; both were rebuilt and re-pass `tools/verify_4xch1_pdfs.py` (`ALL CHECKS PASSED`), and the OL Unit 2 booklet is text-identical to the copy already on Drive.

**Notes.** The two IAL notes books pass their own gates 1–4 (`Production/tools/verify_ial_notes.py`): AS 113 pp, A2 115 pp, with the CP renumbering, cross-references, ΔS_total topic, Grignard/iodoform content, E–Z placement, merged solutions and appendices described in CHECK-03.
