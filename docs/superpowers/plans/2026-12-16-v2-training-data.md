# v2 Training Data Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build v2 training data with real Tesseract OCR and label-less letterhead layouts, train three v2 students, build an independent second external test set, and judge v2 against pre-registered criteria.

**Architecture:** The scan/OCR core moves to a shared module so the training generator can use it without touching the external-set code. `gen-data` gains opt-in v2 features (extra templates, an OCR share, train/val only, separate output dir) that leave v1 output byte-identical. External set 2 reuses the `handmade` pipeline with its own config, root and set name.

**Tech Stack:** Python 3.12, Pydantic v2, Pillow, pypdfium2, Tesseract 5 (`hun`, tessdata_fast), Typer, pytest, llama.cpp, Unsloth (unchanged).

**Spec:** `docs/superpowers/specs/2026-12-16-v2-training-data-design.md`

## Global Constraints

- No test leakage: tune on val only; `make check-leakage` before every training run; never look at model output on external set 2 until all seven runs (3 v1, 3 v2, 1 teacher) are scored.
- v1 data, v1 results, the synthetic test set (`data/test/test.jsonl`) and external set 1 (`data/handmade/`) stay unchanged. `make gen-data` with `configs/data.yaml` must keep producing byte-identical files.
- v2 hyperparameters are identical to `configs/train/qwen3.5-2b.yaml`; only data paths differ. Seeds 20261215, 20261216, 20261217.
- Decoding on external set 2 for v1 and v2: Q8_0 GGUF, greedy, `structured_output: true`, `date_format: true`.
- OCR share: 0.25 of train and val samples; OCR samples get no synthetic noise; drop to the clean/noised version if Tesseract fails or returns < 0.5 of the clean text's characters.
- External set 2: `index_offset: 2000000`, new seed, ~200 cards, `scan_rate: 0.5`, 8–12 layouts, GitHub templates only, set name `test_external2`, root `data/external2`, templates in `templates_external2/`.
- Downloads need the user's explicit permission (repository, files, size) before they happen; downloaded repos go to `.cache/external2_downloads/<owner>__<repo>/`, are treated as untrusted data, and no code from them is run.
- The teacher run on set 2 (~200 calls, ~$1.2) needs the user's approval after the printed estimate.
- Chat in Hungarian; code, comments, commits, docs in English. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Write files with LF line endings (`write_bytes` or `newline="\n"`).
- `make lint` and `make test` (coverage ≥ 95%) pass before every commit.

## Review Focus

1. A long invoice that does not fit one rasterized page: every page is OCR'd and joined in order, nothing silently cut (Task 2 test `test_long_text_spans_pages`).
2. Tesseract fails, times out or returns near-empty text for a sample: the sample falls back to its non-OCR version and is counted in the manifest, the run does not abort (Task 4 test `test_ocr_failure_falls_back`).
3. The OCR pass is interrupted after 40 minutes: rerunning `make gen-data-v2` reuses finished OCR results from the on-disk cache (Task 2 test `test_ocr_cache_hit_skips_tesseract`).
4. A configured font file is missing: config loading fails before any OCR starts (Task 2 test `test_missing_font_rejected`).
5. External set 2 written under the name `test_handmade` would overwrite set 1's predictions in `results/<run>/`: the set name comes from the config (Task 6 test `test_external2_set_name`).

---

### Task 1: Shared scan/OCR module

**Files:**
- Create: `src/hu_invoice/scan.py`
- Modify: `src/hu_invoice/handmade/scan.py`, `tests/test_handmade_fill.py`

**Interfaces:**
- Produces: `hu_invoice.scan` exporting `ScanParams`, `scan_params(rng) -> ScanParams`, `degrade(page, params, seed) -> Image.Image`, `ocr(image, tesseract, lang="hun", tessdata_dir=None) -> str`, `has_language(tesseract, lang="hun", tessdata_dir=None) -> bool`, `clean_ocr_text(text: str) -> str` (the `\f`→`\n`, rstrip, trailing-newline normalization now inline in `scan_and_ocr`).
- `hu_invoice.handmade.scan` keeps `rasterize(pdf, dpi)` and `scan_and_ocr(...)` (same signature), importing the rest from `hu_invoice.scan`.

- [ ] **Step 1:** Add `test_generator_can_use_scan_core` to `tests/test_handmade_fill.py`: `from hu_invoice.scan import degrade, scan_params` imports, and `"handmade" not in Path("src/hu_invoice/scan.py").read_text()`. Add `test_clean_ocr_text`: `clean_ocr_text("a  \fb\n\n") == "a\nb\n"`.
- [ ] **Step 2:** Run `uv run pytest tests/test_handmade_fill.py -k "scan_core or clean_ocr" -v`; expected FAIL (module missing).
- [ ] **Step 3:** Move the code; keep the existing scan tests importing from wherever they import today (both paths must work).
- [ ] **Step 4:** Run `make test`; expected all pass, coverage ≥ 95%.
- [ ] **Step 5:** Commit "Move the scan and OCR core to a shared module".

### Task 2: Rasterize text and OCR it, with a cache; feasibility gate

**Files:**
- Create: `src/hu_invoice/generator/ocr_noise.py`, `configs/ocr_noise.yaml`, `scripts/ocr_feasibility.py`, `tests/test_ocr_noise.py`
- Modify: `src/hu_invoice/config.py`

**Interfaces:**
- Consumes: Task 1's `hu_invoice.scan`.
- Produces:
  - `config.FontConfig(name: str, path: Path, size_pt: int)`; validator: `path` must exist.
  - `config.OcrNoiseConfig(seed: int, sample_rate: float, fonts: list[FontConfig] (min 1), min_char_ratio: float = 0.5, workers: int = 4, cache_dir: Path = Path(".cache/ocr_noise"), tesseract_path: Path, tessdata_dir: Path | None)`.
  - `selected_for_ocr(record_id: str, cfg: OcrNoiseConfig) -> bool` — `random.Random(f"ocr:{cfg.seed}:{record_id}").random() < cfg.sample_rate`.
  - `OcrParams(font: FontConfig, scan: ScanParams, noise_seed: int)` frozen dataclass; `ocr_params(record_id, cfg) -> OcrParams` from `random.Random(f"ocr-params:{cfg.seed}:{record_id}")` (font by `rng.choice`, scan by `scan_params(rng)`).
  - `rasterize_text(text: str, font: FontConfig, dpi: int) -> list[Image.Image]` — white "L" A4 pages at `dpi`, 15 mm margins, line height 1.25 × font size, lines wider than the text area wrap at the last space that fits (or hard-wrap), new page when the area is full.
  - `ocr_text(text: str, params: OcrParams, cfg: OcrNoiseConfig, run_ocr: Callable[[Image.Image], str]) -> str` — rasterize, `degrade(page, params.scan, params.noise_seed + i)` per page, `run_ocr`, join, `clean_ocr_text`; cached in `cfg.cache_dir / f"{sha256(text + repr(params))}.txt"`.
- `configs/ocr_noise.yaml`: seed 20261216, sample_rate 0.25, fonts Consolas (`C:/Windows/Fonts/consola.ttf`) 9 and 10 pt, Courier New (`cour.ttf`) 10 pt, Arial (`arial.ttf`) 10 pt, Times New Roman (`times.ttf`) 11 pt; tesseract and tessdata as in `configs/handmade.yaml`.

- [ ] **Step 1:** Write tests in `tests/test_ocr_noise.py`:
  - `test_selection_rate`: over 10,000 ids `rec-000000…`, the selected share is within 0.25 ± 0.02; same id → same answer.
  - `test_params_deterministic`: `ocr_params("rec-1", cfg) == ocr_params("rec-1", cfg)` and differ for some other id.
  - `test_rasterize_single_page`: a 10-line text gives 1 page, mode "L", size = A4 at the dpi (±1 px), some pixel < 128.
  - `test_long_text_spans_pages`: 400 lines give ≥ 2 pages; `ocr_text` with a fake `run_ocr` returning `f"page{n}"` per call yields `"page0\npage1…"` in order.
  - `test_ocr_cache_hit_skips_tesseract`: second `ocr_text` call with the same input does not call `run_ocr` (counter stays at its first value).
  - `test_missing_font_rejected`: `OcrNoiseConfig` with a font path that does not exist raises `ValidationError`.
  Fonts in tests: `C:/Windows/Fonts/arial.ttf`, with `pytest.mark.skipif` when it does not exist.
- [ ] **Step 2:** Run `uv run pytest tests/test_ocr_noise.py -v`; expected FAIL (imports).
- [ ] **Step 3:** Implement the config classes and `ocr_noise.py` to the signatures above.
- [ ] **Step 4:** Run `uv run pytest tests/test_ocr_noise.py -v`; expected PASS.
- [ ] **Step 5:** Write `scripts/ocr_feasibility.py` (Typer, `--config`, `--seed`, `--n 100`, `--data data/train/train.jsonl`): picks n template-source rows by seeded sample, OCRs their clean text with real Tesseract via `ocr_text`, and writes `results/ocr_feasibility/report.json` with `percent_tokens` (regex `\d{1,2} ?%` in clean text), `percent_kept` (same token verbatim in OCR text), `comma_amounts` (regex `\d,\d{2}\b`), `comma_kept`, the loss rates, and 3 examples of each loss.
- [ ] **Step 6:** Run `uv run python scripts/ocr_feasibility.py --config configs/ocr_noise.yaml`. **Gate:** percent loss ≥ 0.20 and comma loss ≥ 0.05 → continue. Otherwise run once more with `dpi` forced to 200 and blur ≥ 1.0 (add a `scan_profile: default|rough` field to `OcrNoiseConfig` and pass it to the param draw); if the gate still fails, stop and tell the user (fallback: Edge HTML→PDF path, a new task). Do not compare with external set 1.
- [ ] **Step 7:** `make lint && make test`; commit "Rasterize-and-OCR noise for training text; feasibility check" with the report JSON; add a `docs/decisions.md` entry with the gate numbers.

### Task 3: Letterhead templates (label-less, buyer on the left)

**Files:**
- Create: `src/hu_invoice/generator/templates/letterhead_left_buyer.j2`, `letterhead_window.j2`, `letterhead_compact.j2`
- Modify: `src/hu_invoice/generator/render.py`, `src/hu_invoice/generator/splits.py`, `tests/test_render.py` (or the existing render test file), `tests/test_splits.py`

**Interfaces:**
- Produces:
  - `render.EXTRA_TEMPLATES: tuple[TemplateSpec, ...]` — the three ids, family `"letterhead"`, default number/date styles. `TEMPLATES` is unchanged; `TEMPLATES_BY_ID` covers both tuples.
  - `party_lines(p, label: str | None, *, split_address=True)` — `label=None` emits no label line.
  - `splits.template_pools(test_only: Sequence[str], extra: Sequence[str] = ()) -> TemplatePools` — extras (ids from `EXTRA_TEMPLATES`, else `ValueError`) are appended to `seen`.
- Layout rules: seller name, address, tax number, EU VAT number and bank account form an unlabelled letterhead block at the top (field labels like "Adószám:" stay; party labels do not); the buyer block (no label) sits on the left below it, meta (number, dates, payment, currency) on the right via `two_columns`; then items and totals as in the existing templates; `_footer.j2` included. The three differ in letterhead alignment (left / centered / one-line compact) and table separators.

- [ ] **Step 1:** Tests:
  - `test_letterhead_renders_every_value`: for 200 generated records (existing record fixture/generator) and each new template, `missing_values(record.invoice, text) == []`.
  - `test_letterhead_has_no_party_labels`: no word from `LABELS["seller"] + LABELS["buyer"]` appears in the text (case-insensitive, whole word).
  - `test_letterhead_buyer_left`: in the text, the first line containing the buyer's name comes after the seller's name line and begins at column 0.
  - `test_v1_pools_unchanged`: `[t.template_id for t in template_pools(V1_TEST_ONLY).seen]` equals the 13 v1 ids in their current order (`V1_TEST_ONLY` = the four ids of `configs/data.yaml`).
  - `test_extra_pool`: `template_pools(V1_TEST_ONLY, EXTRA_IDS).seen` ends with the three extras; an unknown extra raises `ValueError`.
- [ ] **Step 2:** Run them; expected FAIL.
- [ ] **Step 3:** Implement templates and the two signature changes.
- [ ] **Step 4:** Run the tests; expected PASS. Render 3 samples per new template into the scratchpad and read them once.
- [ ] **Step 5:** `make lint && make test`; commit "Letterhead templates: no party labels, buyer on the left".

### Task 4: v2 splits in `gen-data`, leakage and Makefile

**Files:**
- Create: `configs/data_v2.yaml`
- Modify: `src/hu_invoice/config.py` (`DataConfig`), `src/hu_invoice/generator/splits.py`, `src/hu_invoice/generator/cli.py`, `Makefile`, `tests/test_splits.py`, `tests/test_generator_cli.py` (or the existing gen-data test file)

**Interfaces:**
- Consumes: Task 2's `OcrNoiseConfig`, `selected_for_ocr`, `ocr_params`, `ocr_text`; Task 3's `template_pools(..., extra)`.
- Produces:
  - `DataConfig` new fields: `extra_templates: list[str] = []`, `ocr_config: Path | None = None`, `write_splits: list[Literal["train","val","test"]] = ["train","val","test"]`, `test_path: Path | None = None` (synthetic test file for the leakage check when `test` is not written; None → `out_dir/test/test.jsonl`).
  - `build_sample(..., ocr_cfg: OcrNoiseConfig | None = None)`: when `ocr_cfg` is set and `selected_for_ocr` is true, synthetic noise is skipped and the row gets `treatment: "ocr"`, `noise_ops: ["ocr"]`, `clean_text`, `ocr: {font, size_pt, dpi, angle, blur, noise, jpeg_quality}`, and `text` = clean text (filled by the OCR pass). With `ocr_cfg` set, other rows get `treatment: "synthetic_noise"` or `"clean"`. With `ocr_cfg` None, rows are exactly as today (no new keys).
  - `apply_ocr(rows: list[dict], cfg: OcrNoiseConfig, run_ocr: Callable[[Image.Image], str]) -> Counter[str]` in `splits.py` — runs `ocr_text` for rows with `treatment == "ocr"` in a `ThreadPoolExecutor(cfg.workers)`; on exception or `len(ocr) < cfg.min_char_ratio * len(clean)` the row reverts to its non-OCR version (`maybe_add_noise` on the clean text, `treatment` accordingly, `ocr_dropped: true`); returns counts `{"ocr": n, "ocr_dropped": m}`.
  - Manifest (`MANIFEST_splits.json`) gains per split `by_treatment` and `ocr_dropped` when `ocr_config` is set.
  - `check-leakage` reads the test set from `cfg.test_path` when set.
  - Makefile: `DATA ?= configs/data.yaml`; `check-leakage` uses `--config $(DATA)`; new `gen-data-v2` target (`--config configs/data_v2.yaml`); `finetuned-val` takes `VAL ?= data/val/val.jsonl`.
- `configs/data_v2.yaml`: copy of `configs/data.yaml` with `out_dir: data/v2`, `extra_templates: [letterhead_left_buyer, letterhead_window, letterhead_compact]`, `ocr_config: configs/ocr_noise.yaml`, `write_splits: [train, val]`, `test_path: data/test/test.jsonl`, `leakage.extra_test_sets: [data/handmade/test_handmade.jsonl, data/external2/test_external2.jsonl]`. Also add the external2 path to `configs/data.yaml`'s `extra_test_sets` (skipped while missing; it does not change gen-data output).

- [ ] **Step 1:** Tests:
  - `test_v1_rows_have_no_v2_keys`: `build_sample` without `ocr_cfg` returns no `treatment`/`ocr` key.
  - `test_ocr_row_skips_synthetic_noise`: a record selected for OCR gets `noise_ops == ["ocr"]`, `clean_text`, `treatment == "ocr"`.
  - `test_apply_ocr_fills_text`: fake `run_ocr` returning the clean text uppercased → row text is that, counts `{"ocr": k, "ocr_dropped": 0}`.
  - `test_ocr_failure_falls_back`: fake `run_ocr` raising `subprocess.CalledProcessError` for one row and returning `"x"` for another → both revert, `ocr_dropped == 2`, rows still have `text` and a non-OCR `treatment`.
  - `test_write_splits_train_val_only`: gen-data on a tiny config with `write_splits: [train, val]` writes no `test/` file.
  - `test_leakage_uses_test_path`: check-leakage with `test_path` set reads that file.
- [ ] **Step 2:** Run; expected FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests; expected PASS. `make lint && make test`.
- [ ] **Step 5:** v1 reproducibility check: run `gen-data` with a scratch copy of `configs/data.yaml` whose `out_dir` is in the scratchpad; the three sha256 values must equal those in `data/MANIFEST_splits.json`.
- [ ] **Step 6:** Run `make gen-data-v2` in the background (OCR ≈ 2,400 samples). Expected: train 9000, val 500; `by_treatment.ocr` ≈ 25% per split; `ocr_dropped` < 5% of OCR rows (otherwise stop and look at examples before going on).
- [ ] **Step 7:** `make check-leakage DATA=configs/data_v2.yaml`; expected pass, external2 "Skipping … not built".
- [ ] **Step 8:** Commit code, configs and `data/v2/MANIFEST_*.json` "v2 splits: real OCR share and letterhead templates"; `docs/decisions.md` entry (OCR share, drops, fonts, why v1 output is unchanged).

### Task 5: Freeze the v2 recipe, pre-register, train

**Files:**
- Create: `configs/train/qwen3.5-2b_v2.yaml`, `configs/students/qwen3.5-2b_datefmt.yaml`
- Modify: `docs/SPEC.md` §8, `docs/decisions.md`

**Interfaces:**
- Consumes: Task 4's `data/v2/` and `data/v2/MANIFEST_leakage.json`.
- Produces: run ids `qwen3.5-2b_v2_s20261215`, `_s20261216`, `_s20261217` with GGUF and a `serve.yaml` containing `date_format: true`.

- [ ] **Step 1:** `configs/students/qwen3.5-2b_datefmt.yaml` = `configs/students/qwen3.5-2b.yaml` + `date_format: true`. `configs/train/qwen3.5-2b_v2.yaml` = `configs/train/qwen3.5-2b.yaml` with `student_config` → the datefmt student, `train_data: data/v2/train/train.jsonl`, `leakage_manifest: data/v2/MANIFEST_leakage.json`. Diff the two train configs; only those three lines differ.
- [ ] **Step 2:** Add to `docs/SPEC.md` §8 a paragraph "Pre-registered criteria for v2 (fixed 2026-12-16, before external set 2 exists)" with the design's §4 verbatim in substance: primary = line-item F1 on `test_external2`, v2 vs v1 (`qwen3.5-2b_s<seed>_datefmt`) per matched seed pair, paired bootstrap 2,000 / seed 0; Improvement shown / Not shown / No improvement; secondary list; replication rule vs one teacher run; v2 on set 1 post hoc only.
- [ ] **Step 3:** Commit "Freeze the v2 recipe and pre-register its criteria" and push. From here no change to `data/v2/`, the v2 configs or the criteria.
- [ ] **Step 4:** Start the three trainings sequentially in the background with a scratchpad script: `make train CONFIG=configs/train/qwen3.5-2b_v2.yaml DATA=configs/data_v2.yaml RUN_ID=qwen3.5-2b_v2_s<seed> SEED=<seed>` for each seed (~3.6 h each). Expected: each ends with a GGUF export; `results/<run>/serve.yaml` has `date_format: true`.
- [ ] **Step 5:** Sanity on val (not for choices): `make finetuned-val RUN_ID=<run> VAL=data/v2/val/val.jsonl` and with the default v1 val, per run. Record in `docs/decisions.md`; commit the results.

### Task 6: External set 2 plumbing and the verdict helper

**Files:**
- Create: `src/hu_invoice/verdict.py`, `tests/test_verdict.py`, `configs/external2.yaml`, `templates_external2/README.md`
- Modify: `src/hu_invoice/config.py` (`HandmadeConfig`), `src/hu_invoice/handmade/store.py` (`Paths`), `src/hu_invoice/handmade/cli.py` (`build` gets `--config`), `scripts/error_analysis.py`, `Makefile`, `tests/test_handmade_*.py`, `.gitignore`

**Interfaces:**
- Produces:
  - `HandmadeConfig.test_set_name: str = "test_handmade"`; `Paths(root: Path, test_set_name: str = "test_handmade")`, `Paths.test_set = root / f"{test_set_name}.jsonl"`; every CLI command builds `Paths(root, cfg.test_set_name)`.
  - `verdict.Verdict = Literal["shown", "not_shown", "none"]`; `verdict(estimates: Sequence[float], lower_bounds: Sequence[float], threshold: float, strict: bool = True) -> Verdict` — `"shown"` if every lower bound beats the threshold, else `"not_shown"` if the mean estimate beats it, else `"none"`; "beats" is `>` when `strict`, `>=` otherwise (the v1 replication rule uses `>= 0.95`).
  - `scripts/error_analysis.py` `DATA` gains `"test_external2": "data/external2/test_external2.jsonl"`.
  - Makefile: `HM_CONFIG ?= configs/handmade.yaml`, `HM_ROOT ?= data/handmade` used by all `handmade-*` targets; new `predict-set` target (`RUN_ID=`, `SET_PATH=`, optional `SERVE_RUN=`) that serves a GGUF and predicts `$(SET_PATH)` then scores.
  - `configs/external2.yaml`: copy of `configs/handmade.yaml` with `seed: 20261216`, `index_offset: 2000000`, `templates_dir: templates_external2`, `scan_rate: 0.5`, `test_set_name: test_external2`, `layouts: {}` (filled in Task 7), quotas to be scaled in Task 8.
  - `.gitignore`: `.cache/external2_downloads/`.
- [ ] **Step 1:** Tests:
  - `test_external2_set_name`: `Paths(Path("data/external2"), "test_external2").test_set.name == "test_external2.jsonl"`; default stays `test_handmade.jsonl`.
  - `test_verdict_cases` (hand-computed): `verdict([0.02,0.01,0.03],[0.001,0.002,0.004],0) == "shown"`; `verdict([0.02,0.01,-0.005],[0.001,-0.01,-0.02],0) == "not_shown"`; `verdict([-0.01,0.0,0.005],[-0.03,-0.02,-0.01],0) == "none"`; `verdict([1.013,1.005,1.0],[1.002,0.994,0.989],0.95,strict=False) == "shown"`; `verdict([0.96,0.94,0.97],[0.93,0.90,0.94],0.95,strict=False) == "not_shown"`.
  - Extend `test_training_renderers_never_read_external_templates` to also assert `"external2" not in text`.
- [ ] **Step 2:** Run; expected FAIL. **Step 3:** Implement. **Step 4:** `make lint && make test`; expected PASS.
- [ ] **Step 5:** Commit "Plumbing for a second external test set; verdict helper".

### Task 7: Acquire and adapt the external set 2 templates

**Files:**
- Create: `templates_external2/<id>/{template.html,SOURCE.md,LICENSE}` per accepted template
- Modify: `templates_external2/README.md`, `configs/external2.yaml` (`layouts`)

**Interfaces:**
- Consumes: Task 6's `configs/external2.yaml`, Makefile `HM_*` variables, the template context documented in `templates_external/README.md`.
- Precondition: Task 5 Step 3 is committed (recipe frozen, criteria registered).

- [ ] **Step 1:** For the eight candidate repositories in the spec, get license, default-branch commit and size via `gh api repos/<owner>/<repo>` and the template file list via the contents API. Write the candidate table (repo, license, commit, size, template files) into `templates_external2/README.md`.
- [ ] **Step 2:** Ask the user for download permission, naming each repository, the files and the total size. Wait for the answer; download only what was approved, with `git clone --depth 1` into `.cache/external2_downloads/<owner>__<repo>/`.
- [ ] **Step 3:** Apply the selection rule in order (invoice layout; not a near copy of any of the 22 `templates_external/` templates or an accepted one; permissive license; fillable and exportable offline); stop at 12. Log every accept/reject with its reason in the README. If fewer than 8 qualify, search GitHub for more permissively licensed invoice templates, ask for permission again, and repeat; stop below 8 only after telling the user.
- [ ] **Step 4:** Adapt each accepted template as `templates_external/README.md` describes (Hungarian labels, Jinja tags of the shared context, offline assets, layout and styling kept); assign layout ids `L21…` with number/date styles cycling through all four number styles and four date styles in `configs/external2.yaml`.
- [ ] **Step 5:** Smoke test: `make handmade-cards HM_CONFIG=configs/external2.yaml HM_ROOT=data/external2` with a temporary 1-card-per-layout quota in a scratch copy of the config, then `handmade-fill` for those ids; every template exports a PDF whose extracted text passes the checker. Read each extracted text once.
- [ ] **Step 6:** Commit templates (license permitting), SOURCE.md files, README and config: "Templates for external set 2".

### Task 8: Build external set 2

**Files:**
- Modify: `configs/external2.yaml` (quotas, `cards_per_layout`), `docs/decisions.md`
- Create: `data/external2/MANIFEST.json`, `data/external2/test_external2.jsonl` (committed like set 1's files)

- [ ] **Step 1:** Set `cards_per_layout` so `cards_per_layout × layouts` is the multiple of the layout count closest to 200, and scale set 1's quotas proportionally to that total (rarest first, rounding so the sum matches). Commit the config before generating cards.
- [ ] **Step 2:** `make handmade-cards`, `handmade-fill`, `handmade-sample` with `HM_CONFIG=configs/external2.yaml HM_ROOT=data/external2`. Expected: ~50% scanned; checker drops a few items.
- [ ] **Step 3:** Spot check by Claude: for each of the 40 sampled items, compare the extracted text with the record and record the verdict in the item store through the same fields the review page writes (accept, change label, or exclude with a reason). Report the error rate.
- [ ] **Step 4:** `uv run python -m hu_invoice.handmade.cli build --config configs/external2.yaml --root data/external2`; expected `data/external2/test_external2.jsonl` with ~190–200 rows.
- [ ] **Step 5:** `make check-leakage` (v1, default `DATA`) and `make check-leakage DATA=configs/data_v2.yaml`; both must pass with set 2 included. Any failing set 2 item is removed (excluded in the store, rebuilt) and logged in `docs/decisions.md`.
- [ ] **Step 6:** Commit "External set 2: N invoices from M new layouts" with the manifest and a decisions entry (counts, scan share, checker drops, spot-check error rate).

### Task 9: Evaluate and report

**Files:**
- Create: `scripts/v2_verdict.py`, `results/verdicts/v2.json`
- Modify: `docs/decisions.md`

**Interfaces:**
- Consumes: Task 6's `verdict()`, `make predict-set`, `make compare`, `make error-analysis SET=test_external2`; runs from Tasks 5 and 8; v1 arm = `qwen3.5-2b_s<seed>_datefmt` (existing serve.yaml with `date_format: true`).

- [ ] **Step 1:** Predict set 2 with the three v1 arms and the three v2 runs: `make predict-set RUN_ID=<run> SET_PATH=data/external2/test_external2.jsonl` (v1 arms: add `SERVE_RUN=qwen3.5-2b_s<seed>`; the whole sequence is `make eval-set2`). v2 runs also on `data/test/test.jsonl` and `data/handmade/test_handmade.jsonl` (the latter post hoc).
- [ ] **Step 2:** Teacher on set 2: run `infer predict` with `configs/teacher/extract_groq.yaml` and run id `teacher_gptoss120b_v2` (same run, new set file), without `--yes`; show the user the printed estimate (~200 calls, ~$1.2) and wait for approval before confirming.
- [ ] **Step 3:** `make compare` for: each v2 vs its v1 seed on `test_external2` and `test`; each v1 and v2 vs the teacher on `test_external2`; each v2 vs v1 on `test_handmade` (post hoc).
- [ ] **Step 4:** Write `scripts/v2_verdict.py` (Typer, `--config` unused/recorded, `--seed`): reads the comparison JSONs, applies `verdict()` (primary: `difference.line_items_f1`, threshold 0, strict; replication: `ratio.field_accuracy`, threshold 0.95, non-strict), adds secondary metrics and the scanned/unscanned breakdown from each run's `metrics_test_external2.json` (`breakdowns.scanned`), writes `results/verdicts/v2.json`. Run it.
- [ ] **Step 5:** `make error-analysis RUN=<run> SET=test_external2` for seed 20261215 of v1 and v2 and the teacher.
- [ ] **Step 6:** `docs/decisions.md` entry with the pre-registered verdicts first, then secondary and post-hoc numbers, mean ± std over seeds. `make lint && make test`; commit results and push. Report to the user in Hungarian, losses included.
