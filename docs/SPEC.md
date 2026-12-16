# SPEC: Hungarian Invoice Extraction via Distillation

## 1. Goal and hypothesis

**Hypothesis:** A 1–3B open-weight model, QLoRA-fine-tuned on teacher-generated data, reaches at least 95% of a large open-weight teacher's field-level accuracy on Hungarian invoice extraction, at under 5% of the cost per 1,000 invoices and with lower latency, and runs on a laptop CPU.

The project succeeds if it answers that question with trustworthy numbers, whether the answer is yes or no.

**Deliverables**
1. Public GitHub repo with reproducible pipeline
2. Fine-tuned LoRA adapter + merged GGUF on Hugging Face Hub
3. Synthetic dataset + hand-verified test set on Hugging Face Hub (the test set is a small public benchmark)
4. Hugging Face Space demo: paste invoice text → JSON + validation report
5. README written results-first, plus an optional longer blog post

## 2. Task definition

**Input:** Plain text of one Hungarian invoice (from a PDF text dump, an email body, or OCR output). Images and PDFs are out of scope for v1; a v2 stretch goal is OCR on rendered images.

**Output:** One JSON object conforming to the schema in §3. Fields not present in the invoice are `null` (never invented).

**Single shared prompt:** All models (teacher, untuned student, fine-tuned student) use the same instruction prompt from `prompts.py`, so the comparison is fair. Few-shot baselines add examples drawn only from `train/`.

## 3. Output schema

```python
class Party(BaseModel):
    name: str
    tax_number: str | None       # Hungarian adószám, "12345678-2-41"
    eu_vat_number: str | None    # "HU12345678"
    address: str | None
    bank_account: str | None     # "12345678-12345678-12345678" or IBAN

class LineItem(BaseModel):
    description: str
    quantity: Decimal
    unit: str | None             # "db", "óra", "kg", "hó", ...
    unit_price_net: Decimal
    vat_rate: VatRate            # see below
    net_amount: Decimal
    vat_amount: Decimal | None
    gross_amount: Decimal | None

VatRate = Literal[
    "27", "18", "5", "0",                              # vatPercentage
    "AAM", "TAM", "KBAET", "KBAUK", "EAM", "NAM",      # vatExemption/case
    "ATK", "EUFAD37", "EUFADE", "EUE", "HO",           # vatOutOfScope/case
    "FAD",                                             # vatDomesticReverseCharge
]
# Codes follow NAV Online Számla 3.0 (see docs/decisions.md, 2026-12-08).
# AAM = alanyi adómentes, TAM = tárgyi adómentes,
# KBAET / KBAUK = Közösségen belüli adómentes termékértékesítés (KBAUK: új közlekedési eszköz),
# EAM = EU-n kívüli export, NAM = egyéb nemzetközi ügylethez kapcsolódó mentesség,
# ATK = ÁFA tv. hatályán kívüli, EUFAD37 / EUFADE = másik tagállamban fordított adózású
# (37. § szerinti / egyéb), EUE = másik tagállamban nem fordított adózású, HO = harmadik ország,
# FAD = belföldi fordított adózás (ÁFA tv. 142. §)

class Invoice(BaseModel):
    invoice_number: str
    invoice_type: Literal["normal", "storno", "modifying", "advance"]
    issue_date: date             # számla kelte
    delivery_date: date | None   # teljesítés dátuma
    due_date: date | None        # fizetési határidő
    payment_method: Literal["bank_transfer", "cash", "card", "other"] | None
    currency: Literal["HUF", "EUR", "USD"]
    seller: Party
    buyer: Party
    line_items: list[LineItem]
    total_net: Decimal
    total_vat: Decimal
    total_gross: Decimal
```

Verify the Hungarian domain details above (VAT codes, tax number rules) against current NAV documentation before finalizing, and record the source in `docs/decisions.md`.

## 4. Validators (`validators.py`)

These serve three purposes: checking generated data, scoring "consistency" of model outputs, and post-processing in the demo.

- **Tax number (adószám):** format `NNNNNNNN-N-NN`.
  - First 8 digits (törzsszám): the 8th is a check digit. Weights 9,7,3,1,9,7,3 over digits 1–7; check = (10 − sum mod 10) mod 10.
  - 9th digit (ÁFA-kód): 1–5.
  - Last two digits (county code): valid set {02–20, 22–44, 51} (NAV spec §4.1: 02–20 companies, 22–40 sole proprietors, 41–44, 51).
- **EU VAT number:** `HU` + the 8-digit törzsszám (must match the tax number when both are present).
- **Bank account:** 2×8 or 3×8 digits, weights 9,7,3,1 repeating; check = (10 − sum mod 10) mod 10. Digit 8 checks digits 1–7. 2×8: digit 16 checks 9–15. 3×8: digit 24 checks 9–23 (digit 16 is free). Source: 35/2017 MNB rendelet, 1. melléklet. IBAN: `HU` + 2 check digits + 24 digits, mod-97 check.
- **Arithmetic:** quantity × unit_price_net ≈ net_amount per line; sum of lines = totals; net + VAT = gross. Tolerance ±1 HUF per line for rounding (±0.01 for EUR/USD).
- **Dates:** issue_date ≤ due_date; delivery_date within a reasonable window of issue_date.

Unit-test every validator against hand-computed examples, including ones that should fail.

## 5. Data generation

### 5.1 Records (`generator/records.py`)
Generate ground-truth `Invoice` objects first. Labels are correct by construction.
- Company names: combine Hungarian name parts + legal forms (Kft., Zrt., Bt., Nyrt., e.v.). Include sole traders (egyéni vállalkozó) with personal-style names.
- Addresses: realistic Hungarian format (`1052 Budapest, Váci utca 12. 3/4.`) using a list of real town names and postal code ranges, with fictional street numbers.
- Tax numbers and bank accounts: random but checksum-valid.
- Line items: sector-specific catalogues (IT services, construction, catering, retail goods, consulting, transport) with plausible prices.
- Distribution: mix of 1–15 line items, mixed VAT rates, ~10% EUR invoices, ~5% storno/modifying, ~10% with missing optional fields.

### 5.2 Rendering to text (`generator/render.py`, `teacher_render.py`)
Each record becomes input text in several ways:
- **Template renders (deterministic):** 15–25 Jinja templates imitating common layouts (classic table, two-column header, compact receipt-like, invoicing-software exports). Vary number format (`1 234 567,50`, `1.234.567,50`, `1234567,5`), date format (`2026.12.08.`, `2026. 12. 08.`, `2026. december 8.`), labels (e.g. "Vevő" / "Megrendelő" / "Vásárló"), and field order.
- **Teacher renders (free-form):** an LLM writes the invoice as an email body or freelancer-style invoice given the JSON. To keep the project free to run, this "render teacher" is a mid-size open-weight model served locally by llama.cpp (see §6). After generation, **verify that every non-null value appears in the text** (after normalization). Discard failures.
- **Noise (`noise.py`):** applied to ~25% of samples — OCR-style character swaps (`0/O`, `1/l`, `ő/ö`, `ű/ü`, dropped accents), broken line wraps, merged columns, stray header/footer text.

### 5.3 Splits
- **Template-disjoint splits:** a subset of templates (~20%) is reserved for `test/` only, so the test measures generalization to unseen layouts.
- Sizes: train up to 10k, val 500, synthetic test 500.
- **External-template test set** (`data/handmade/`, the headline test set): 200 held-out records filled automatically into ~20 **third-party templates** (Word and Excel templates, permissively licensed HTML invoice templates) that the training generator never uses, exported to PDF by the real tools (Word, Excel, Edge) and turned back into text by PDF text extraction; a share also goes through a simulated scan and real OCR (Tesseract). The record is the label; an automatic checker drops items whose text lost a value, and a random sample of 40 is reviewed by hand (the error rate found is reported). A planned extra slice of 10–20 fully hand-made invoices was dropped (see `docs/decisions.md`); the pipeline still accepts them. Caveat, stated in the README: layouts are new to the model but field contents come from the same generator as the training data. Report results on both test sets separately.
- **Leakage check (`make check-leakage`):** MinHash or n-gram Jaccard similarity between every test item and train/val; fail if any pair exceeds a threshold (start at 0.8).

## 6. Teacher

- **Zero-cost constraint:** the project must run without paying for APIs or GPUs. Every teacher is an open-weight model (permissive license, so training on outputs raises no terms-of-service questions) reached through an OpenAI-compatible endpoint configured in `configs/teacher/*.yaml`.
- Two uses, two teachers:
  - (a) **render teacher:** writes free-form invoice text. A mid-size model served locally by llama.cpp on the RTX 3060 (12 GB): no rate limits, no cost, slower.
  - (b) **extraction teacher:** the **baseline extraction** on the test sets and the yardstick of the hypothesis. A large open-weight model (≥100B) on a provider's free tier; daily rate limits make this a multi-day, resumable job. If a provider's terms restrict this use, note it in `docs/decisions.md` and switch provider.
- Note on "distillation": training targets come from ground-truth records rather than from teacher extractions (labels are exact). Also run one ablation training on **teacher extractions** of the train inputs instead of ground truth to show the difference; this is the classic distillation setting and makes for an interesting result. Under the free-tier limits the ablation uses a 2k-item train subset, compared against ground-truth training on the same 2k items.
- Disk cache all calls; track tokens and cost per call in `results/costs.jsonl` (the billed cost, which is 0 here). The cost table of §9 uses the provider's list price for paid use.

## 7. Models and training

- **Student candidates:** 2–3 current small open-weight instruction models in the 0.5–3B range (choose the newest strong multilingual ones at project start; record the choice and reason). Pick one as the primary.
- **Method:** QLoRA (4-bit base) via Unsloth or TRL `SFTTrainer`. Loss on the assistant response only.
- **Starting hyperparameters** (tune on `val/` only): LoRA r=16, alpha=32, dropout 0.05, all linear projections targeted; lr 2e-4, cosine schedule, warmup 3%; 2–3 epochs; max seq length 4096 (prompt + invoice + answer: p99 ≈ 2.7k tokens, 13% exceed 2048); effective batch size 16.
- **Ablations (each is a chart in the README):**
  1. Training set size: 500 / 2k / 5k / 10k
  2. Model size: e.g. 0.5B vs 1.5B vs 3B
  3. Ground-truth labels vs teacher-extracted labels (2k-item train subset, see §6)
  4. With vs without noisy samples in training
- Final numbers: 3 seeds, mean ± std.

## 8. Evaluation (`evaluate.py`)

Run every model through `infer.py` on the same test sets, save raw predictions to `results/<run_id>/predictions.jsonl`, then score.

**Metrics**
| Metric | Definition |
|---|---|
| JSON validity | % of outputs that parse and validate against the schema |
| Field exact match | per scalar field, after normalization (Decimal compare for money, ISO for dates, whitespace/case-insensitive for strings) |
| Overall field accuracy | micro-average across all scalar fields |
| Line-item F1 | match predicted to gold items with Hungarian algorithm on description similarity, then precision/recall/F1 on item fields |
| Fully-correct invoice rate | % of invoices with every field correct (strict, the "real-world" metric) |
| Consistency rate | % of outputs passing all validators in §4 |
| Null discipline | rate of hallucinated values for fields that are null in gold |

**Uncertainty:** every headline metric carries a 95% percentile-bootstrap interval over invoices; model comparisons (student vs teacher, ablations) resample the same invoices for both models and add McNemar's exact test on fully-correct invoices (`make compare`).

**Pre-registered success criteria** (fixed 2026-12-15, after the main runs were scored on val and
before any student was run on a test set; only the teacher has seen the test sets):

- **Accuracy (decides the hypothesis).** Test set: the external-template set
  (`data/handmade/test_handmade.jsonl`, 193 invoices), whose layouts no student was trained on.
  Metric: overall field accuracy. Statistic: the ratio student / teacher from the paired
  bootstrap of `make compare` (2,000 resamples of the same invoices, seed 0, 95% percentile
  interval). Teacher: the scored run `teacher_gptoss120b_v2` (gpt-oss-120b, prompt extract-v2,
  T=1); any extra teacher runs are reported for its variance and do not replace it. Student: the
  three main runs of `configs/train/qwen3.5-2b.yaml` (seeds 20261215-17), each served as its
  Q8_0 GGUF on llama-server with greedy, JSON-schema-constrained decoding (`make finetuned-test`).
  - **Met:** the lower bound of the interval is >= 0.95 for all three seeds.
  - **Not shown:** the mean of the three point estimates is >= 0.95, but some lower bound is below.
  - **Not met:** the mean of the three point estimates is < 0.95.
- **Reported alongside, without changing the verdict:** fully-correct rate (ratio, difference and
  McNemar's p), the same comparison on the synthetic test set, JSON validity, consistency and
  null discipline, each as mean +/- std over seeds with the per-seed intervals.
- **Cost:** met if the student's cost per 1,000 invoices (§9: GPU hourly price / measured vLLM
  throughput) is < 5% of the teacher's billed cost per 1,000 invoices on the same test set. The
  GPU and its hourly price are written into the benchmark config before the throughput is
  measured.
- **Latency:** met if the student's p50 latency per invoice at concurrency 1 is below the
  teacher's, both measured from the same machine on the same invoices.
- **Laptop CPU:** met if the Q4_K_M or Q8_0 GGUF completes the external test set on a laptop CPU
  (hardware reported); its accuracy is reported against the GPU numbers.
- **No tuning after this point.** Nothing measured on a test set feeds back into training,
  prompts or decoding. Any change made after test results are seen is reported as post hoc,
  next to the pre-registered numbers, never instead of them.

**Pre-registered criteria for v2** (fixed 2026-12-16, before external set 2 exists; the v2 data,
configs and these criteria do not change after the commit that adds them):

- **Primary (does the fix work?).** Test set: external set 2 (`test_external2`), independent
  layouts that neither v1 nor v2 was trained on. Metric: line-item F1. Statistic: v2 minus v1
  per matched seed pair (v2 `qwen3.5-2b_v2_s<seed>` vs v1 `qwen3.5-2b_s<seed>_datefmt`, the
  pre-registered v1 GGUFs served with `date_format: true`, seeds 20261215-17), from the paired
  bootstrap of `make compare` (2,000 resamples of the same invoices, seed 0, 95% percentile
  interval; `line_items_f1` is already bootstrapped). Both arms decode greedily, with
  schema-constrained output and `date_format: true`.
  - **Improvement shown:** for every seed pair the lower bound of the 95% interval of (v2 - v1)
    is > 0.
  - **Not shown:** the mean of the three point differences is > 0, but some lower bound is <= 0.
  - **No improvement:** the mean of the three point differences is <= 0.
  - Why line items and not overall field accuracy: field accuracy covers only the 20 scalar
    fields, so the main student-only weakness (item `vat_rate`, 87.0% vs the teacher's 93.9% on
    external set 1) and dropped decimal commas in item amounts barely reach it. What is left for
    it to measure is the seller/buyer swap, which depends on which templates happen to be
    selected.
- **Targeted secondary (reported, not deciding):** overall field accuracy; item `vat_rate`
  accuracy; consistency; the count of line VAT-rate mismatches; seller/buyer swaps; each of these
  also on the scanned subset of set 2; fully-correct rate; JSON validity; hallucination. Also v2
  vs v1 on the synthetic test set, to show that nothing regressed. Subset numbers come from the
  per-invoice scores (`breakdowns.scanned`), without new bootstrap code unless that is cheap.
- **Replication of the v1 rule.** v1 and v2 each vs the teacher on set 2, with the v1 rule
  above (Met / Not shown / Not met on the 0.95 field-accuracy ratio). The reference is one
  teacher run on set 2, set up as `teacher_gptoss120b_v2` (prompt extract-v2, T=1, strict
  schema); extra teacher runs would only show its variance and never replace it.
- **Post hoc, labelled as such:** v2 on external set 1 (`data/handmade/`). That set already
  informed the v2 recipe, so it is reported next to the v1 numbers and never as a verdict.

**Breakdowns:** per field, per template family (seen vs unseen layouts), clean vs noisy, HUF vs EUR, number of line items.

**Error analysis:** sample 50 failures of the best student, categorize manually (number format, date confusion, seller/buyer swap, missed line item, hallucination, broken JSON, ...), and write the table into the README.

## 9. Serving and benchmarks

- **vLLM** (GPU): merged model, JSON-schema-guided decoding. Measure throughput (invoices/s) and p50/p95 latency at concurrency 1, 8, 32.
- **llama.cpp** (CPU): GGUF Q4_K_M and Q8_0. Measure latency on a typical laptop; report the hardware.
- Measure the accuracy impact of quantization and constrained decoding (with vs without).
- **Cost per 1,000 invoices:**
  - Teacher: actual token counts × current API price (record the date of the pricing).
  - Student: GPU hourly price ÷ measured throughput; state the GPU and price assumption (training and benchmarks run on a local RTX 3060; the cloud price is an assumption for comparison).
- **FastAPI** endpoint `POST /extract` → `{invoice, validation_report, latency_ms}`.
- **Demo (Gradio, HF Space):** paste text or pick a sample → JSON, highlighted validation issues, side-by-side with a teacher output cached for the samples.

## 10. README structure (results-first)

1. One-sentence summary + headline results table (teacher vs untuned vs fine-tuned: accuracy, fully-correct rate, p95 latency, cost/1k, runs on)
2. Demo link + GIF
3. Why this task (Hungarian specifics that make it hard)
4. Approach diagram (data generation → training → eval → serving)
5. Ablation charts
6. Error analysis table
7. Limitations (synthetic training data, text-only input, test set size)
8. Reproduce it (commands + hardware + approximate cost)
9. What I'd do next

All numbers and charts are generated by `make report`.

## 11. Milestones

| # | Phase | Done when |
|---|---|---|
| 0 | Repo setup | `make setup lint test` pass in CI (GitHub Actions) |
| 1 | Schema + validators + normalization | Full unit test coverage of §3–4 |
| 2 | Record generator + template renderer | 10k records, all pass validators; 20 samples look realistic when reviewed |
| 3 | Teacher client + free-form renders + noise | Value-presence check passes; costs tracked |
| 4 | Splits + hand-verified test set + leakage check | Leakage check passes; external-template test set built (~200 items after the checker, 40 spot-checked by hand) |
| 5 | Evaluation + baselines | Teacher, zero-shot and few-shot student scored with breakdowns |
| 6 | Fine-tuning + ablations | Primary model trained, 3 seeds; ablation results saved |
| 7 | Serving + benchmarks | vLLM and llama.cpp numbers; cost table |
| 8 | Demo + release | HF Space live; adapter, GGUF and dataset on HF Hub |
| 9 | Write-up | README complete via `make report`; error analysis written |

## 12. Out of scope (v1)

Image/PDF input and layout models, multi-invoice documents, NAV Online Számla XML integration, user accounts or databases. Note them under "What I'd do next".
