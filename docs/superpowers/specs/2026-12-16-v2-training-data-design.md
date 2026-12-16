# v2 training data: real OCR noise and label-less layouts — design

Status: draft for approval, 2026-12-16 (builder check done).

## Intent

The pre-registered v1 student (Qwen3.5-2B, three seeds) met the accuracy criterion on the
external-template set, but the post-hoc error analysis (`docs/decisions.md`, 2026-12-15) found
two weaknesses the teacher does not have, both from **real Tesseract OCR** on scanned invoices:

- "27%" is read as "279"/"2799"; the student writes an exemption code (KBAET, FAD) where the
  teacher infers 27% from net and VAT (18% of sampled student failures vs 1% for the teacher;
  82 line VAT mismatches vs 4; most of the consistency gap).
- The decimal comma disappears ("843,42 EUR" -> "84342 EUR"); the student copies the number,
  the teacher recovers it from the totals (8% vs 2%).

The synthetic noise in the training data (`noise.py`) never produces either artifact, so the
student never saw real OCR output. A third weakness is shared with the teacher: in layouts with
no "Eladó/Vevő" labels where the buyer stands on the left, both swap seller and buyer (28% vs
33%). No training template has that shape.

Why: for the portfolio, show that a measured weakness turned into a targeted fix whose effect is
measured honestly, on data whose failures nobody has looked at. These findings came from the
test set, so the fix must be judged on a **new, independent external set**.

## Goals

1. A v2 training set (train + val) that contains real OCR output and label-less, buyer-left
   layouts, built reproducibly from the same records as v1.
2. A second external-template test set ("external set 2") from third-party templates never used
   before, built with the existing automatic pipeline.
3. v2 students (three seeds, same hyperparameters as v1) compared with the v1 students and the
   teacher on external set 2, against criteria fixed in `docs/SPEC.md` before any model sees
   external set 2.
4. As a by-product, a replication of the v1 headline claim (student >= 95% of teacher field
   accuracy) on new layouts.

## Non-goals

- No hyperparameter changes; v2 differs from v1 in training data only. Val is a sanity check,
  not a tuning set.
- No schema change, no teacher relabelling, no new model sizes.
- No change to v1 data, the synthetic test set or external set 1. v1 results stay as they are.
- No separate ablation of "OCR only" vs "templates only" in this round (it would cost another
  ~11 GPU hours; can follow later if the combined effect is worth explaining).

## Anti-goals (failure even if it technically works)

- Any choice about v2 data or external set 2 made after seeing a model's output on external
  set 2.
- Choosing external set 2 templates because they suit v2 (e.g. picking label-less layouts to
  show off the new templates).
- Reporting v2's gain on external set 1 as a headline; that set guided the fix, so its numbers
  are post hoc only.
- Making the user do manual data work.

## Constraints

- CLAUDE.md golden rules: no test leakage (run `make check-leakage`), synthetic data only,
  reproducible runs under `results/<run_id>/`, honest reporting with mean +/- std over 3 seeds,
  schema untouched.
- Downloading third-party templates needs the user's explicit permission: ask once per source
  with repository, files and size, before downloading.
- The teacher run on external set 2 makes ~200 paid API calls (> 100): print the estimate
  (~$1.2, from the ~$1.1 of the 193-invoice set 1 run) and wait for approval.
- GPU: local RTX 3060 12 GB; three trainings of ~3.6 h each. No cloud GPU.
- Tesseract 5 with `hun` (tessdata_fast, already in `.cache/tessdata`) and the scan degradation
  of `src/hu_invoice/handmade/scan.py` exist and are reused.

## Approaches considered

**How v2 is judged** (user's choice: A).
- A. New third-party templates -> external set 2. Truly independent; costs ~1 day and a
  download permission. **Chosen.**
- B. The existing external set, labelled post hoc. Cheap but biased, because the fix was
  designed from its failures.

**How training text gets real OCR noise** (builder's call, with a feasibility gate).
- Rasterize the text render directly to an image with PIL (several fonts and sizes), then
  `degrade()` and Tesseract. Fast, no external tool, deterministic.
- Put the text render into simple HTML, print it to PDF with headless Edge, then the same scan
  path as external set 1. Closer to set 1's pipeline but slower and needs Edge.
- Chosen: PIL first. Step 1 of the plan is a feasibility check: OCR ~100 PIL rasterizations and
  confirm the target artifacts appear at a non-trivial rate ("%" lost or turned into digits;
  decimal comma dropped). If they do not, use the Edge path instead.

**How the seller/buyer swap is addressed** (builder's call).
- New text templates with no party labels, seller as a letterhead and the buyer's address block
  on the left. Chosen: it gives the model the layout and the evidence it needs (tax number,
  bank account and letterhead position mark the seller).
- Rejected: relabelling or post-processing rules, which would not generalize.

## Design

### 1. v2 training data (`data/v2/`, v1 data untouched)

- Same records and split assignment as v1 (`configs/data.yaml` seed); output to
  `data/v2/train/train.jsonl` and `data/v2/val/val.jsonl` via a new config
  `configs/data_v2.yaml`. The synthetic test set is not rebuilt.
- **Real-OCR share:** ~25% of train and val samples (template and teacher renders alike) are
  rasterized, degraded with `scan.degrade` (random dpi, skew, blur, noise, JPEG as in
  `scan_params`) and read by Tesseract (`--psm 4`, `hun`). The OCR text is the input; the label
  stays the record, as for external set 1. These samples get no synthetic noise. Of the rest,
  the existing synthetic noise applies at its current rate. Each row records
  `source_treatment: clean | synthetic_noise | ocr` and the scan parameters.
- Rasterization: monospace fonts keep the text templates' columns; include at least one
  proportional font so column alignment sometimes breaks, as in real documents. Fonts used must
  exist on the build machine; record font name and size per row.
- Guard: drop an OCR sample (fall back to its clean/noised version) if Tesseract fails or
  returns less than half the characters of the clean text; count and report drops.
- **New templates:** 2–3 Jinja text templates in a new family (e.g. `letterhead`): seller name,
  address and identifiers as an unlabelled letterhead at the top; buyer block on the left with
  no "Vevő"-type label; meta on the right. Designed from the error analysis only, never from
  external set 2. One member of the new family is test-only per the existing family rule only
  if the family has 3+ templates; the synthetic test set is not rebuilt, so in practice all new
  templates are train/val-only.
- Leakage: extend `make check-leakage` to cover `data/v2/` against the synthetic test set and
  both external sets (set 2 from the moment it exists; see §3).
- Make target: `make gen-data-v2`.

### 2. v2 students

- Config `configs/train/qwen3.5-2b_v2.yaml`: identical to `configs/train/qwen3.5-2b.yaml`
  except the data path. Seeds 20261215–20261217 (same as v1, so seed pairs are matched).
- Decoding for both v1 and v2 on external set 2: Q8_0 GGUF, greedy, `structured_output: true`,
  `date_format: true` (so the comparison isolates the data change).
- Run ids `qwen3.5-2b_v2_s<seed>`.

### 3. External set 2 (`data/external2/`)

- Built with the existing pipeline (`src/hu_invoice/handmade/`: fill -> export -> scan + OCR ->
  checker) and a new config `configs/external2.yaml`: new seed, `index_offset: 2000000` (fresh
  held-out records), same quotas as set 1 scaled to 200 cards, `scan_rate: 0.5` (set 1 had 0.3; more scanned
  invoices give the OCR hypothesis enough cases, and every number is also reported for the
  scanned and unscanned parts), 8–12 layouts
  (`L21`…), ~17–20 cards per layout.
- **Template selection rule, fixed before downloading:** go through the candidate sources in
  this order and accept a template if it is (a) an invoice layout, (b) not a near copy of any of
  the 22 templates in `templates_external/` (including the unused `word4`, `excel3`) or of
  another accepted one, (c) permissively licensed or an Office gallery template kept locally,
  and (d) fillable and exportable offline. Stop at 12. GitHub sources only: the Office gallery
  templates of set 1 had to be saved by hand from Word, which this round avoids. If fewer than
  8 qualify, search GitHub for further permissively licensed invoice templates and apply the
  same rule; stop below 8 only after reporting it. Every rejection and its reason is logged
  in `templates_external2/README.md` before any model is run on the set.
  Candidate sources (all MIT unless noted): `kimai/invoice-templates`,
  `Keleo/kimai2-invoice-templates`, `nirajrajgor/html-invoice-templates`,
  `barbosa89/invoice-template`, `Invoicebus/html-invoice-generator`,
  `FlowPayroll/flowpayroll-freelancer-invoice-templates`, `sahrullahh/invoice-template-html`,
  `vinay20045/simple-invoice-template`.
- Templates live in `templates_external2/` (same structure and rules as `templates_external/`);
  training renderers never read it (extend the existing guard test).
- Spot check: 40 random auto-accepted invoices are compared with their records by Claude (not
  the user), as for set 1; the error rate is reported.
- Order of work, for independence: v2 data recipe frozen and committed -> criteria
  pre-registered -> templates downloaded and set 2 built. Nobody looks at model output on set 2
  until all seven runs (3 v1, 3 v2, 1 teacher) are done and scored.
- Leakage: `make train` runs `check-leakage` first, as the golden rule requires; at that point
  set 2 does not exist yet, so the check covers the synthetic test set and set 1 (the leakage
  config lists set 2 only once it exists). Set 2 uses fresh records (`index_offset: 2000000`)
  and new templates, so a leak is unlikely; once set 2 is built, `make check-leakage` runs again
  with it, before any evaluation. A set 2 item that fails is removed from set 2 (logged in
  `docs/decisions.md`), so no training is lost.

### 4. Pre-registered criteria (to be added to `docs/SPEC.md` §8 before set 2 exists)

- **Primary (does the fix work?):** line-item F1 on external set 2, v2 vs v1, paired
  bootstrap (2,000 resamples, seed 0) per matched seed pair (`make compare` already bootstraps
  `line_items_f1`). *Improvement shown*: every pair's 95% lower bound of (v2 − v1) > 0. *Not
  shown*: mean difference > 0 but some lower bound <= 0. *No improvement*: mean difference <= 0.
  Why line items and not overall field accuracy: field accuracy covers only the 20 scalar
  fields, so the main student-only weakness (item `vat_rate`, 87.0% vs the teacher's 93.9% on
  set 1) and dropped decimal commas in item amounts barely reach it; what is left for it to
  measure is the seller/buyer swap, which depends on which templates happen to be selected.
- **Targeted secondary (reported, not deciding):** overall field accuracy; item `vat_rate`
  accuracy; consistency; count of line VAT-rate mismatches; seller/buyer swaps; all of these on
  the scanned subset too; fully correct; JSON validity; hallucination. Also v2 vs v1 on the
  synthetic test set, to show nothing regressed. Subset numbers come from the per-invoice
  scores (`breakdowns.scanned`), without new bootstrap code unless it is cheap to add.
- **Replication:** v1 and v2 each vs the teacher on set 2 with the v1 rule (Met / Not shown /
  Not met on the 0.95 field-accuracy ratio). The reference is one teacher run on set 2, as in
  v1 (`teacher_gptoss120b_v2` setup: prompt extract-v2, T=1, strict schema); extra teacher runs
  would only show its variance and never replace it.
- **Post hoc, labelled as such:** v2 on external set 1.

### 5. Reporting

- Results under `results/<run_id>/`, comparisons via `make compare`, error analysis via
  `make error-analysis` (extended to accept `SET=test_external2`).
- `docs/decisions.md` entries for each non-obvious choice; README tables later come from
  result files (`scripts/make_report.py`, Phase 9).

## Cost and time (estimate)

- Data v2 and templates: ~0.5–1 day; OCR of ~2,400 samples: ~1 h CPU, parallel.
- v2 training: 3 x ~3.6 h on the local GPU (can run overnight, and while set 2 is built).
- External set 2: ~1 day (adapting ~12 templates, exports, scans).
- Inference: 6 student runs on set 2 + 3 on synthetic test, ~1.5 h GPU.
- Money: teacher on set 2 ~$1.2 (approval needed). No GPU rental.

## Left to the builder

- Font list and sizes, exact OCR share split between template and teacher renders, the
  letterhead templates' wording and spacing, parallelism of the OCR step.
- Card-per-layout counts once the number of accepted templates is known (keep ~200 cards).
- Whether to reuse `handmade` CLI commands with a `--config` or add thin wrappers; keep the
  Makefile targets working and add `gen-data-v2`, `external2` targets.
