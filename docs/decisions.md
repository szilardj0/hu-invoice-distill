# Design decisions

Short log of non-obvious choices and why, 2–3 lines each. Newest at the bottom.

## 2026-12-08 — Phase 0: repo setup

- **Python 3.12 pinned, `>=3.11` supported.** Newest version the GPU stack (PyTorch, vLLM,
  Unsloth) supports reliably; CI also tests 3.11 so the floor stays honest.
- **Heavy ML dependencies arrive as extras in the phase that needs them,** so setup stays fast and
  works on Windows/CPU. vLLM doesn't install on Windows, so it gets its own `serve-gpu` extra.
- **Makefile targets for later phases exist and fail loudly** ("not implemented yet (Phase N)").
- **The spec lives in `docs/SPEC.md`,** where CLAUDE.md expects it.

## 2026-12-08 — Phase 1: schema, validators, normalization

- **Sources for Hungarian rules:** NAV Online Számla 3.0 interface spec, EN edition 2026-02-12
  ([nav-gov-hu/Online-Invoice](https://github.com/nav-gov-hu/Online-Invoice)), and 35/2017. MNB
  rendelet 1. melléklet ([njt.jog.gov.hu](https://njt.jog.gov.hu/jogszabaly/2017-35-20-2C)).
- **SPEC §4 had two errors, now corrected:** county codes are 02–20, 22–44, 51 (22–40 are sole
  proprietors); in a 3×8 account, digit 24 checks digits 9–23 and digit 16 is free.
- **Törzsszám check digit (9,7,3,1,9,7,3) is unpublished by NAV;** verified by hand against several
  large companies' public tax numbers, which are not committed (golden rule 2).
- **VatRate uses NAV's full code set** (user-approved SPEC change): "EU" split into EUFAD37 /
  EUFADE / EUE, plus KBAUK, EAM, NAM, ATK, HO; `FAD` kept for domestic reverse charge.
- **Money is a JSON number, never a string,** and `"number"` in the JSON schema for vLLM. Values a
  float can't carry exactly are refused at serialization instead of silently rounded.
- **Validators judge values, not formatting:** they accept exactly what the `normalize.py`
  canonicalizers accept (any whitespace or `-` separators, any case).
- **Line VAT must match the rate code:** net × rate for percentages, 0 for every other code. NAV
  requires zero line VAT for exempt, out-of-scope (incl. EUE, HO) and reverse-charge lines.
- **VAT group members (VAT code 4) skip the EU-VAT-equals-tax-number check:** the community VAT
  number belongs to the group (VAT code 5), not the member (NAV spec 2.1.4).
- **HU IBANs must embed a valid domestic account;** non-HU EU VAT numbers get a format check only,
  since their checksums differ per country.
- **Tolerance is 1 HUF (0.01 EUR/USD) per line,** so totals may drift by that much per line. A
  changed total often trips two checks (e.g. VAT and gross); tests expect both.
- **Delivery date must be within ±90 days of the issue date:** a sanity bound for swapped or
  misread dates, not a legal rule.
- **Numbers parse the Hungarian way by default:** lone comma = decimal, `1.234` = 1234, written
  precision kept. `dot_decimal=True` reads `2.500` as 2.5 for dot-decimal machine exports.
- **Dates parse year-first only;** day-first `08.12.2026` is rejected rather than guessed. Month
  names match without accents to survive OCR noise.
- **String comparison keeps accents:** ő vs ö is a real error in a name; only case, whitespace and
  Unicode composition are normalized.
- **Invisible characters are written as `\u` escapes** and ruff's RUF001–003 stay on, so a no-break
  space or Unicode minus can't slip into the source unseen.
- **`make test` enforces branch coverage ≥ 95 %** (Phase 1 ends at 100 %).

## 2026-12-09 — Phase 2: record generator

- **Records come from VAT scenarios** (domestic, AAM seller, TAM, EU goods/services, export, ...)
  weighted in `configs/generation.yaml`, so every NAV code appears with a plausible buyer and item.
- **Each record is seeded by (seed, index):** record i is identical whatever N is, so adding
  records never reshuffles existing ones.
- **The 0 % rate depends on the delivery date:** newspapers from 2024-01-01, prescription drugs from
  2026-09-01 (NAV); before that, the same items are 5 %.
- **Domestic currency weights are tuned so the overall EUR share is ~10 %** (SPEC §5.1), since
  EU/export scenarios use EUR more often.
- **`gen-records` writes a MANIFEST.json** (seed, config hash, output hash, validator failures) and
  exits non-zero if any record fails a validator.
- **Value-presence matching is lenient on format, strict on value:** every number/date style is
  accepted, but "38 100" is not found inside "138 100". Numbers are matched on text whose
  whitespace is not collapsed, so templates must separate table columns by 2+ spaces (or `|`).
- **Templates are layout only:** label synonyms, number/date styles, the item table and legal notes
  are prepared in `render.py`; 17 Jinja layouts in 5 families (classic, two-column, receipt,
  export, letter) so Phase 4 can hold out whole layouts. Every template is tested to show every
  non-null value of 250 records.
- **Renders carry the legally required extras** (VAT-exemption notes, the original invoice number on
  storno/modifying invoices, the VAT in HUF with an exchange rate on foreign-currency invoices), so
  the student learns to ignore numbers that aren't labels.
- **Reverse charge (FAD) is decided per invoice,** not per line: it covers the whole construction
  job, so mixing FAD and 27 % for similar services on one invoice would be unrealistic.

## 2026-12-09 — Phase 2 review fixes

- **Modifying invoices are never full reversals:** several lines → a strict subset is credited;
  one line → a partial quantity change or a unit-price correction (up or down). A full reversal
  is a storno, and half the "modifying" class had been exactly that.
- **Value presence got stricter, since it will gate teacher renders:** a negative amount needs its
  minus sign (or parentheses); a value needed by n fields must occur n times; text fields and
  identifiers must be whole words; payment words must follow a payment label; a normal invoice
  must not call itself storno/advance; "Vevő: <seller name>" counts as a swap. It still does not
  prove each value sits next to its own label.
- **Every generation rate that shapes labels lives in the config;** purely cosmetic choices (name
  patterns, floor/door numbers) stay in code, and MANIFEST.json also records a hash of the
  generator code and vocabulary so any data change shows up.
- **The date range bounds every date:** delivery dates are clamped to its start.

## 2026-12-09 — Phase 3: zero-cost teachers

- **The project must cost nothing to run** (user decision). Training and benchmarks run on the
  local RTX 3060 (12 GB); no API or GPU is paid for.
- **Two teachers, both open-weight:** a mid-size model served locally by llama.cpp writes the
  free-form renders (unlimited, slow); a large model on a provider's free tier does the baseline
  extraction. The hypothesis now says "large open-weight teacher" instead of "frontier teacher".
- **The teacher-label ablation shrinks to a 2k-item train subset,** compared with ground-truth
  training on the same 2k items, because 10k extraction calls do not fit free-tier limits.
- **The render teacher gets pre-formatted facts, not raw JSON:** values come already written in a
  Hungarian number/date style chosen per request, so style variety is controlled by us and a
  teacher copying them verbatim passes the check (tested on every scenario).
- **Teacher renders are also checked for invented values:** any tax number, bank account,
  IBAN/EU VAT-shaped string or date that the record does not contain discards the render, since a
  null gold label next to an invented value would teach the student to ignore real data. Invented
  amounts or names are not detected.
- **Rejected renders get one retry with a different style/layout prompt,** and the manifest logs
  the keep rate by line count, style and invoice type, so a bias towards short invoices is visible.
- **Noise keeps the gold labels** ("1O 5OO" is still 10 500): the student should recover true
  values from OCR-damaged text. Noise has its own config so changing it does not alter records.
- **Teacher renders are also checked for mislabels:** in "Label: value" pairs, an identifier,
  currency code or date under the wrong label ("Bankkártya: <account>", "Áfa: HUF",
  "Cégjegyzékszám: <tax number>") discards the render. gpt-oss-20b made such slips in about a
  third of its texts. The prompt's "Számla típusa: normál számla" line is removed from texts.
- **Render teacher runs at low reasoning effort, up to 3 attempts per record.** On the same 20
  first-attempt prompts, medium effort kept 7 vs 6 texts but took ~3x the tokens (~48 s vs
  ~15 s per call), so low effort yields more kept texts per hour.
- **The render teacher is Qwen3.6-35B-A3B, not gpt-oss-20b** (both Apache 2.0, both local). On the
  same 20 first-attempt prompts Qwen kept 16 texts vs 6, wrote natural Hungarian, and rarely
  mislabeled; it is slower per token (~20 vs ~40 tok/s, MoE experts partly in RAM) but needs no
  reasoning tokens (~28 s per call). Qwen4 (Dec 2026) does not fit 12 GB VRAM + 32 GB RAM at a
  usable quantization. gpt-oss's config stays in configs/teacher/render_local_gptoss.yaml.
- **Render throughput is CPU-bound, so concurrency helps little.** 8 fresh prompts per setup on the
  RTX 3060 + i7-7700: 1 slot 23.5 s/call; 4 parallel slots 18.8 s/call (x1.25); moving more MoE
  experts to the GPU (--n-cpu-moe 20 or 16) fills the 12 GB and got slower (21.9, 34.9 s/call).
  Kept setting: --n-cpu-moe 24, 4 slots, client concurrency 4; output order stays deterministic.

## Phase 4: hand-made test set

- **Labels come from held-out generated records, not from typing.** The user types 200 data cards
  into real tools (20 layouts x 10) and exports them; the record is the gold label, so labels start
  exact and only tool-induced differences (rounding, dropped fields) need fixing. Card records use
  indices >= 1,000,000 (never produced by gen-records). Category quotas oversample rare cases
  (storno, modifying, advance, foreign currency/buyer, exemptions, long invoices).
- **Checker plus two review steps.** value_presence, invented-value and mislabel checks, and the
  arithmetic validators run on every text/label pair; an invoice enters the test set only after
  two "checked" steps on the exact same label and text (a content fingerprint), so any edit resets
  them. Own invoices (own-NNN) are labeled in the same local page; the teacher never drafts labels,
  so the test set cannot favour the teacher's mistakes.
- **Automated instead of typed (2026-12-10).** Typing 200 cards by hand (~25-35 h) was not
  sustainable. Cards are now filled into third-party templates by script and exported to PDF by
  Word/Excel/Edge; a share goes through a simulated scan + Tesseract OCR. What stays manual: a
  random 40-item spot check (its error rate is reported) and 10-20 fully hand-made own invoices.
  Weakness kept visible in the README: only the layout is unseen, the contents share the
  generator's distribution. Test-only templates live under `templates_external/` and are never
  read by the training renderers (enforced by a test).
- **13 external templates, checked on two extractions (2026-12-10).** 9 Invoice Ninja designs,
  sparksuite, Inambe, anvilco (MIT) and tahirtaous (Unlicense) were adapted by
  `scripts/adapt_invoiceninja.py` / `scripts/adapt_html_templates.py` (markup and CSS kept,
  labels translated, values as Jinja tags). Narrow cells wrap, so a value counts as present if
  the layout text (model input) or the reading-order text of the same PDF contains it, with
  "word-\nword" rejoined; numbers and dates use no-break spaces as invoicing software prints them.
  Items still failing (5 of 130 on the first run: mid-word wraps, a clipped footer) are left out,
  which slightly favours easy layouts; the keep rate is in MANIFEST.json.
- **7 Office gallery templates, kept local (2026-12-10).** Layouts L14-L20 are Word (4) and
  Excel (3) gallery invoices, chosen from 9 saved so that no two share a design. Their license
  forbids redistribution, so `original.*` and the adapted `template.*` are git-ignored; the
  adapter (`scripts/adapt_office_templates.py`) and each SOURCE.md are committed, and so are the
  extracted texts, so the test set itself is reproducible from the repo. Two changes beyond
  relabelling: kerning off in one Word template (with it, Word writes "á" as "a" plus a separate
  accent and no PDF reader recovers the values) and its invisible title recoloured. The checker
  now also accepts a payment method printed under a "Fizetési mód" column header (left-aligned
  table cells keep their column in layout text). 194 of 200 filled items pass; 6 are left out.
- **OCR slice is hard, and its ceiling is reported (2026-12-10).** Tesseract 5.5 with
  tessdata_fast `hun` (fetched by `make tessdata`, checksum-pinned) read the 64 simulated scans
  (200-300 dpi, blur, noise, JPEG 35-75). Headers come through; small table text does not
  ("1892,11" -> "189211", "27%" -> "2796"): about 26% of label values are not literally in the
  OCR text, mostly line-item numbers and VAT rates. Labels stay the record (the invoice says
  what it says), so no model can reach 100% on this slice; it is reported separately, next to
  the share of values present in its input as an upper bound.
- **Splits are by record, one sample per record (2026-12-12).** 10k records -> 9000 train /
  500 val / 500 test by a seeded shuffle of ids. A record with an accepted teacher render uses it
  (1923 records, ~19% of each split), the others a template render; noise is decided per record
  in every split, and noisy rows keep `clean_text` for the "without noise" ablation. One sample
  per record keeps a label from appearing twice; train is 9k, inside the SPEC's "up to 10k".
- **Four test-only templates, one per family with 3+ members** (classic_footer_bank,
  two_col_buyer_first, export_fixed, letter_numbered: 4 of 17). Half of the template-rendered
  test samples use them (189 of 500), so "seen vs unseen layout" has enough items on both sides
  while unseen layouts stay recognisable documents of a known family.
- **Leakage check is exact, not MinHash.** Character 5-gram Jaccard (lowercased, whitespace
  collapsed) with prefix filtering finds every pair at or above the threshold without numpy;
  ~2 min for 693 test items x 9500 train/val. It also fails on any shared record id or identical
  gold label. Result on the real data: no pair reaches 0.5 (brute force on a sample: nearest
  train items at 0.17-0.37, even from the same template), a planted near copy scores 0.97.
- **No hand-made own invoices in v1; the external-template set stays at 193 (2026-12-12).**
  User decision: no manual invoice making. Phase 4's "≥200 hand-verified items" becomes "the
  external-template set is built": 200 filled, 6 dropped by the checker, 1 excluded in the spot
  check. The README states the caveat this leaves: every test invoice's contents come from the
  training generator; only layouts (and OCR) are new. The own-invoice path stays in the code.

## 2026-12-12 — Phase 5: evaluation

- **Outputs are scored field by field even when they fail the schema.** One bad VAT code
  should not zero out twenty right fields; JSON validity is its own metric. An output that is
  not a JSON object scores nothing (gold-null fields are not "right" by accident), and a key
  missing from a parsed object counts as null.
- **Field comparison by kind:** money as Decimal (a numeric string counts, a bool does not),
  dates as ISO days, enum/VAT codes exact, identifiers without spaces/hyphens and
  case-insensitive, text NFC + case-folded + whitespace-collapsed with accents kept. So a model
  that copies "Villanyszerelesi" from accent-dropped noisy input is wrong: gold is the invoice.
- **Line items are paired by description similarity plus agreeing fields** (Hungarian
  algorithm, own implementation, tested against brute force). Description alone mispairs
  repeated or OCR-garbled descriptions. Item P/R/F1 are micro over item fields:
  tp / (8 x predicted items), tp / (8 x gold items).
- **Hallucination rate** covers scalar fields and the nullable fields of matched items that are
  null in gold. **Fully correct** = every scalar field right, same item count, every item right.
- **One prompt for every model** (`prompts.py`, PROMPT_VERSION extract-v1): field list with
  types, Hungarian label hints, number/date rules and the NAV VAT codes. Few-shot examples are
  clean train rows from different families, the same for every input, and `build_messages`
  refuses any example not from the train split. Smoke run on 3 test items with gpt-oss-120b:
  all valid JSON, field accuracy 0.98.
- **Pre-run review before paying for the teacher run (2026-12-12).** Settings that would force
  a rerun were fixed first:
  - **Schema-constrained decoding for every model.** Requests carry `response_format`
    (json_schema, strict) derived from `schema.Invoice` (titles and `format` dropped, dates
    described as YYYY-MM-DD). Groq runs gpt-oss-120b in strict mode (constrained decoding,
    checked with a test call); llama-server and vLLM accept the same field, so the teacher and
    the students decode under the same constraint. Adds ~650 prompt tokens per call.
  - **gpt-oss sampling follows its model card** (temperature 1, top_p 1) instead of greedy:
    one of 128 zero-shot test calls at temperature 0 looped in its reasoning until max_tokens.
    max_tokens rises from 4000 to 16384. Reasoning text is now cached for error analysis.
  - **Teacher settings are chosen on val, not test.** `infer predict --param KEY=VALUE` runs
    variants (reasoning effort, temperature) on val items; the 128 test predictions made with
    the old settings are a superseded partial run, not tuned on and not reported.
  - **Max sequence length for training is 4096, not 2048:** 13% of train samples (system prompt
    + invoice + answer) exceed 2048 tokens (p99 ~2.7k, max ~3.1k), and truncation would cut the
    answers' ends.
- **The teacher run is paid, about $1-1.5 (user decision, 2026-12-12).** The free tier's 200k
  tokens per day would stretch the run over ~7 days. Groq's Dev tier bills gpt-oss-120b at
  $0.33 / $0.71 per million input / output tokens; `extract_groq.yaml` logs that price, and
  shares every cache-key field with `extract_free.yaml`, so anyone can still reproduce the run
  for free, only slower. Cost estimates now show the expected cost (mean completion tokens of
  earlier calls) next to the max_tokens worst case.
- **Teacher settings and prompt v2, chosen on val (2026-12-12).** Pilot on the first 60 val
  items, all with strict schema decoding (100% valid JSON in every run):
  low effort / T=1: fully correct 70%, fields 98.7%; medium / T=1: 75%, 98.8%; low / T=0:
  72%, 98.6%. Medium was never worse item by item (3 more right, 0 fewer) at ~27% more cost
  per call, so the teacher runs at medium effort, temperature 1. The errors common to all
  three were systematic: computed line VAT/gross amounts that the invoice does not print, OCR
  confusions copied into identifiers ("1O414552"), and accents not restored on accent-dropped
  input. Prompt extract-v2 adds one rule for each. On the same 60 items: fully correct 90%,
  fields 99.8%; on 60 fresh val items (60-119), not looked at before: 83%, 99.4%, consistency
  100%, hallucination rate 1.8% (clean inputs 100% fully correct, noisy 44%). Pilot cost
  $0.43 in all. Results are in `results/pilot_val_*`.
- **Teacher baseline on both test sets (2026-12-12): gpt-oss-120b, prompt v2, medium effort.**
  Synthetic test (500): valid JSON 100%, fields 99.4%, line-item F1 99.5%, fully correct 86.2%
  (clean 94.9%, noisy 55.0%; seen layouts 84.6%, unseen 88.9%), consistency 98.6%,
  hallucination 1.7%. External-template test (193): valid 96.9%, fields 89.4%, item F1 93.9%,
  fully correct 41.5% (PDF text 60.2%, OCR 0%). The external set is much harder: OCR loses
  values, wrapped address lines are taken in part, and on 4 of 20 layouts, where only position
  tells the parties apart (no "Eladó"/"Vevő" in the text, or the label lands next to the wrong
  block), the teacher swaps seller and buyer (24 of 28 items). The test set stays as built;
  swaps go into the error analysis (SPEC §8) instead of a breakdown made up after the fact.
- **Groq strict mode can still reject an output** ("Generated JSON does not match the expected
  schema", `json_validate_failed`; here a null total_vat). The rejected text (`failed_generation`)
  is the model's answer, so it is cached and scored as invalid JSON, not retried: 5 of 193
  external-set items. The first rejection, on a synthetic test item, stopped the run before
  this handling existed; that item was requested once more on resume and is scored on the
  second answer. Rejected calls report no usage, so their tokens are logged as 0.
- **Spend: $1.52 in all** for the teacher (pilot $0.43, test runs $1.09) at Groq list price,
  an upper bound since cached input tokens bill at half price.
- **Student candidates (2026-12-12): Qwen3.5-2B, Gemma 4 E2B, Ministral 3 3B**, all Apache 2.0,
  multilingual, current (2025-12 to 2026-04), supported by Unsloth and llama.cpp. Qwen3.5 also
  comes in 0.8B and 4B, for the size comparison. Left out: EuroLLM-1.7B (Hungarian, but 2024
  and weak at following instructions), Llama 3.2 (older, custom license), models without
  Hungarian. The main student is chosen on val, not test, from the untuned baselines.
- **Untuned student baselines run like the student will:** zero-shot prompt v2, Q8_0 GGUF on
  llama-server, output constrained to the schema, greedy, thinking off. Gemma 4's chat
  template thinks by default (2-4x the tokens, and one of 8 smoke-test items ran out of
  tokens); the distilled student answers in JSON directly, so the baseline does too.
- **Untuned student baselines on val (500), 2026-12-12:** fully correct / fields / item F1:
  Gemma 4 E2B 40.4% / 96.6% / 94.3%, Ministral 3 3B 33.6% / 97.8% / 94.1%, Qwen3.5-2B
  8.4% / 94.3% / 86.6% (teacher on val: 83.3% fully correct). Qwen's gap is mostly one habit:
  it writes the exemption code "AAM" for 27% and 5% VAT (712 item fields) and leaves the seller's
  bank account null (136 items). Habits like these are what fine-tuning removes, so the untuned
  ranking alone does not pick the student.
- **Fine-tuned Ministral is served with `--reasoning-format none`.** llama.cpp has a dedicated
  Ministral 3 chat handler (thinking blocks, schema JSON inside ```json fences). For the
  fine-tuned model, which writes plain JSON, it put the whole reply in `reasoning_content`, left
  it unconstrained, and the model repeated the JSON until max_tokens (every val reply hit 4096).
  With reasoning parsing off the same GGUF stops after one valid JSON. The flag is per run
  (`TrainConfig.server_args`, recorded in `export.json`); the untuned baseline did not need it.
- **Gemma 4 E2B dropped from the pilots (2026-12-13).** Its QLoRA run did not fit in 12 GB
  with 4k-token sequences (batch 2): 670 s per step, about 19 hours for one epoch on 2k rows,
  stopped at step 13 of 115. Batch 1 might fit, but at several hours per try for the model
  with the highest memory need it was not worth it. The primary student is chosen between
  Qwen3.5-2B and Ministral 3 3B (pilots on val: 91.8% and 94.6% fully correct, one seed each).

## 2026-12-14 — Review before the main training runs

- **The pilot comparison was not fully controlled.** Unsloth packs documents by default and
  then changes gradient accumulation to keep roughly the documents per step: Qwen ran 2 x 5
  (17.9 documents per step, 112 steps), Ministral 2 x 4 (14.4, 139 steps), while the saved
  configs say 2 x 8. Ministral got 24% more optimizer steps, so part of its val lead (+2.8
  points fully correct, paired 95% interval [+0.8, +4.8], McNemar p = 0.009) may be that.
- **Training now runs 1 x 16 without packing, and checks it.** Exactly 16 documents per step
  (SPEC §7), no padding, the least memory, and no packed rows to trust: packing hybrid models
  such as Qwen3.5 (linear-attention layers carry state) needs per-document handling inside the
  library. `packing` is a config field; with false, training stops if the trainer's batch shape
  differs, and `train_log.json` records the shape that ran. On the RTX 3060, Qwen3.5-2B LoRA
  took 17 s per step (16 documents, peak 8.4 GB): faster per document than the packed pilot.
- **Ablation 4 trains on the clean text of the same records.** `select_rows` dropped noisy
  rows instead, which would have mixed "no noise" with "fewer, different invoices".
- **The train subset has its own seed (`data_seed`),** so the 3 seeds of one ablation point vary
  only the training randomness, and **long runs checkpoint and resume** (`checkpoint_steps`,
  `make train RESUME=1`), for preemptible cloud GPUs.
- **A fine-tuned student's cache key includes its GGUF hash and server flags (`cache_salt`).**
  The model name alone let a re-exported model reuse the old one's cached answers; once, they
  had to be deleted by hand.
- **Every headline metric has a 95% bootstrap interval, and comparisons are paired.** The test
  sets are samples: the teacher's 41.5% fully correct on the external set is [34.7%, 48.2%].
  `make compare` resamples the same invoices for both models and adds McNemar's exact test;
  claims such as "the student reaches 95% of the teacher" are made on its intervals.
- **Qwen3.5 trains with 16-bit LoRA, not QLoRA** (SPEC §7 says QLoRA): Unsloth advises against
  4-bit Qwen3.5 (large quantization error), and 16-bit fits (8.4 GB). Ministral and Gemma use
  QLoRA, which their size needs on 12 GB.
- **Rows longer than max_seq_length are left out, not cut,** since a cut answer teaches an
  unfinished JSON; `train_log.json` lists them (none at 4096 so far).
- **Training libraries are an optional uv group (`train`, PyTorch from its CUDA 13 index),** so
  setup and CI stay light; `make train` adds the group.
- **The render-teacher trials' manifests are committed** (`data/trial_*`, `teacher_renders_trial`):
  they back the gpt-oss vs Qwen3.6 and reasoning-effort numbers above.
- **Controlled pilots (2026-12-14): Ministral still leads, by less.** Same 2k rows, one epoch,
  125 steps of 16 documents, no packing. Val fully correct: Qwen3.5-2B 92.4% [90.0, 94.6]
  (first pilot 91.8%; paired difference +0.6 [-1.2, +2.2], p = 0.65, so the batch shape barely
  mattered), Ministral 3 3B 94.6% [92.4, 96.4]. Ministral vs Qwen: +2.2 points [0.0, +4.4],
  fully correct only by Ministral 20 invoices, only by Qwen 9, McNemar p = 0.061. Both fail
  mostly on OCR-noised inputs (Qwen 31 of 38 failures, Ministral 22 of 27), in item units and
  descriptions and in addresses. Cost on the RTX 3060: training 81 vs 23 minutes, val
  inference 24 vs 15 minutes, Q8_0 GGUF 3.65 vs 2.01 GB.
- **Primary student: Qwen3.5-2B (2026-12-14).** Ministral 3 3B was 2.2 points ahead on val fully
  correct in the controlled pilots (p = 0.061), but it is 1.7x the size, trains 3.5x slower and
  serves 1.6x slower on the RTX 3060, and the hypothesis is about cost and latency as much as
  accuracy. Qwen3.5 also comes in 0.8B / 2B / 4B, which makes the model-size ablation one family.
  The README reports Ministral as the larger, slightly more accurate alternative, with both pilots.
  Main runs: `configs/train/qwen3.5-2b.yaml`, all 9000 rows, two epochs (1125 steps of 16
  documents, about 3.5 hours a seed on the RTX 3060), three seeds.

## 2026-12-15 — Main runs of the primary student

- **Three seeds of `configs/train/qwen3.5-2b.yaml` (9000 rows, two epochs, 1126 steps of 16
  documents, 3.4-3.6 hours each on the RTX 3060).** Val, mean +/- std over seeds 20261215-17:
  fully correct 99.2% +/- 0.2 (99.4, 99.2, 99.0), fields 99.98%, item F1 99.91%, valid JSON 100%,
  hallucination 0.08%. The teacher scores 83.3% fully correct on val. Val comes from the same
  generator and templates as train, so it says little about the hypothesis; the external
  template test set decides it. Leakage check before every seed: 0 shared records, labels or
  near duplicates.
- **The 13 remaining val failures over three seeds are real errors, not a metric bug:**
  OCR-noised names and one IBAN with a repeated digit (6), a quantity and unit price swapped (1),
  a free-form teacher render where "A Napilap termékből" kept its prose (3), a unit the model
  missed (1), and a unit the model read that the label lacks (2; see the next entry).
- **Known label noise: teacher renders that add units.** `check_render` does not catch a unit
  that the rendering model writes for an item whose record has none (for example "2 | db").
  Affected: 17 of 9000 train rows, 1 of 500 val rows (val-rec-003215), 3 of 500 synthetic test
  rows (labels inspected, no model involved). The model that reads the unit is marked wrong on
  that item. Left as is for now: it is under 0.6% of any split and works against every model alike;
  fixing it means re-rendering or relabelling and rescoring, which is a decision for the user.
- **Unsloth computes the frozen 16-bit base in int8 on this GPU.** On the RTX 3060 it runs LoRA's
  frozen bfloat16 base weights in int8 (rotated, int32 accumulation) because it measured faster;
  `UNSLOTH_LORA_BASE_INT8=0` keeps bfloat16. The weights, the merged model and the GGUF stay
  bfloat16 / Q8_0; only the base's matmuls during training are int8. The controlled Qwen pilot ran
  the same way, so the comparisons hold. "LoRA on the 16-bit base" in the configs means the
  stored weights, not the training arithmetic.
- **Success criteria pre-registered before any student saw a test set (SPEC section 8).** The
  hypothesis is decided on the external-template test set by the paired student / teacher ratio
  of field accuracy: met only if the 95% lower bound is >= 0.95 for all three seeds. Field
  accuracy is near its ceiling on the synthetic test set (teacher 99.4%), where the 95% bar would
  be almost automatic, so that set and the fully-correct rate are reported but do not decide.
  Fixed now, with only the teacher's test results in `results/`, so the bar cannot move with
  the student's numbers.

## 2026-12-15 — Pre-registered test results

- **Accuracy criterion: met.** External-template test set (193 invoices), paired ratio of field
  accuracy, student / teacher: seed 20261215 1.013 [1.002, 1.025], seed 20261216 1.005
  [0.994, 1.016], seed 20261217 1.000 [0.989, 1.009]; every lower bound is >= 0.95 (SPEC
  section 8). Field accuracy 89.9% +/- 0.6 against the teacher's 89.4%. The bar is relative:
  both models still miss about one field in ten on layouts they have not seen.
- **Reported alongside.** External set: fully correct 39.9% +/- 4.5 (45.1, 37.8, 36.8) vs the
  teacher's 41.5%, no seed significantly different (McNemar p 0.22-0.31); consistency 68.1%
  +/- 2.7 vs 78.2%, below the teacher for every seed (ratio intervals all under 1); JSON validity
  96.6% +/- 1.8 vs 96.9%; hallucination 4.6% vs 4.4%. Synthetic test set: field accuracy 99.83%
  vs 99.40%, fully correct 97.6% +/- 0.2 vs 86.2% (McNemar p < 0.001 for every seed).
- **The student's invalid outputs are dates.** All 20 schema failures over three seeds on the
  external set are date fields: mostly an amount such as "167330" written into a `due_date`
  that the invoice does not have, and days such as "2025-01-00". The request schema has no
  `format: date`: it was dropped for every model so that Groq's strict mode accepts it (entry of
  2026-12-12), so dates were free strings. (An earlier version of this entry blamed
  llama-server; a probe shows it does enforce `format: date` when it is sent.) The teacher's
  six failures are different (amounts and VAT codes as unparseable strings). Any fix to the
  decoding schema is post hoc and will be reported next to these numbers, not instead of them.
- **Seed spread is large on the external set** (fully correct 36.8-45.1%): with 193 invoices and
  unseen layouts, a single seed would have given a misleading picture in either direction.
- **Error analysis (post hoc, `make error-analysis`).** Rule-based categories
  (`scripts/error_analysis.py`), checked by reading examples of each; an invoice can fall in
  several. External set, student seed 20261215 (best on val; 50 of its 106 failures sampled,
  seed 0) vs the teacher (all 113 failures): address 42% vs 38%, seller and buyer swapped 28% vs
  33%, name or identifier 24% vs 30%, item amounts 28% vs 30%, item description 20% vs 23%,
  **VAT percentage read as an exemption code 18% vs 1%**, **decimal point dropped 8% vs 2%**.
  - Shared by both models, so a property of the layouts: swaps happen in templates with no
    "Eladó/Vevő" labels where the buyer stands on the left (anvilco, invoiceninja-creative), and
    addresses break where two text columns interleave after PDF extraction or OCR.
  - Student-specific: real Tesseract OCR turns "27%" into "279" or "2799" (no scanned external
    invoice keeps a "%"); the teacher infers 27% from net and VAT, the student writes KBAET or FAD.
    The synthetic OCR noise of the train split never touches "%", so the student never saw this.
    It is also most of the consistency gap (82 line VAT mismatches vs the teacher's 4).
  - Student-specific: in scanned EUR/USD invoices Tesseract drops the decimal comma
    ("843,42 EUR" becomes "84342 EUR"); the student copies the number, the teacher recovers it
    from the totals. All four sampled cases are scanned and use comma layouts. (An earlier
    version of this entry blamed dot-decimal notation; reading the OCR text showed otherwise.)
    So both student-specific weaknesses have one cause: the student never saw real OCR output.
  These findings come from the test set, so any change of training data made because of them is
  post hoc and needs an independent set of new layouts to be judged without bias.
- **Date format in decoding (post hoc).** Re-ran the three pre-registered students with
  `date_format: true` (same GGUFs, same greedy decoding; run ids `qwen3.5-2b_s<seed>_datefmt`).
  External set: JSON validity 96.5% +/- 1.8 -> 100.0% for every seed; field accuracy
  89.9 -> 90.0% +/- 0.6; fully correct 39.9 -> 40.4% +/- 4.4; consistency 68.0 -> 68.9% +/- 1.8
  (teacher 78.2%, ratio intervals still all under 1); hallucination unchanged at 4.6%. Synthetic
  test set unchanged within 0.1 point. So the constraint removes the invalid outputs and nothing
  else; the consistency gap is the VAT-percentage OCR problem above, not dates. The pre-registered
  numbers stay the headline; these are reported next to them as a post-hoc decoding change.
- **OCR-noise feasibility gate (v2).** Rasterized the clean text of 100 seeded template-source
  train rows (Consolas/Courier New/Arial/Times, 200-300 dpi, default scan profile) and read
  them with real Tesseract (`scripts/ocr_feasibility.py`, `results/ocr_feasibility/report.json`).
  Percent tokens: 279, none survived (loss 100%, gate 20%; Tesseract writes "272" for "27%").
  Decimal-comma amounts: 144, 125 kept (loss 13.2%, gate 5%). Gate passed with the default
  profile, so no `scan_profile` option was added.

## 2026-12-16 — v2 training data built

- **v2 splits (`make gen-data-v2`, `data/v2/`).** Same 9,000 train / 500 val records as v1; the
  synthetic test set is v1's. Real OCR on 25% of rows: train 2,252 OCR rows kept and 29 dropped
  (1.3%; Tesseract output under half the clean text, so the row kept its non-OCR version), val
  121 kept and 2 dropped. Treatments in train: clean 5,061, OCR 2,252, synthetic noise 1,687.
- **The letterhead family takes ~15% of rows** (train 1,323 of 9,000; val 74): a record's
  template is drawn uniformly from the seen pool, which grew from 13 to 16 templates, so the
  three new layouts get 3/16 of template-rendered rows and every other family a little less.
  Accepted rather than down-weighted: the pool rule is the v1 rule, and changing the draw would
  add a second knob to a recipe that should differ from v1 only in its data sources.
- **Leakage check passed** (`make check-leakage DATA=configs/data_v2.yaml`): 0 shared records,
  labels or near duplicates against the synthetic test set and external set 1; external set 2
  is checked once it exists.

## 2026-12-16 — external set 2 templates

- **11 templates accepted** under the pre-registered rule (log: `templates_external2/README.md`).
  Four of them load Bootstrap 3.3.7 from a CDN; with the user's approval the stylesheet came
  from `twbs/bootstrap@v3.3.7` (size and git blob verified) and each of those templates carries
  a local copy, so exports stay offline and use the templates' own styling.
- **"Near copy" was read as set 1 read it** for `word4`/`excel3`: the same blocks in the same
  places with the same distinctive features and table shape. Shared conventions (parties side by
  side above the items, a letter's recipient left and details right) do not count; two close
  calls (Kimai docx-company against Kimai DIN 5008, FlowPayroll against `tahirtaous`) are logged.
- **Layout ids L21-L31** come from a new `first_layout` option (default 1, so set 1's cards keep
  L01-L20); 198 cards at 18 per layout (11 x 18) give every layout the same number; the set-1 quotas are scaled by 0.99 (largest remainder: foreign_currency 24, domestic_normal 57).

## 2026-12-16 — external set 2 built

- **195 invoices from 11 new layouts (L21-L31)**, 106 scanned (54%). 198 cards were filled and
  exported (109 OCR'd); the checker dropped 3 (`problems`): hm-059 and hm-062 (L24) and hm-080
  (L25), all because the buyer's bank account is not printed by the template.
- **L25 template fix (first build had dropped 11 of 18).** `kimai-xlsx-simple` put the buyer name
  and address in adjacent cells of one row; the extractor joined them without a separator
  ("Vevő: Tatranský Obchod s.r.o.Hlavná 18, ...") and clipped long names at the cell width, and
  long item descriptions wrapped mid-word, so the checker could not find the values. The name
  was present but glued or clipped, not left out. Fix before any model saw set 2: address on its
  own row ("Vevő címe"), columns B/E/F widened (`scripts/adapt_external2_templates.py`, recorded in
  the template's SOURCE.md); the 18 L25 cards were refilled with the same scan choice per card
  and only hm-080 remains dropped (17 of 18 kept).
  The one L25 spot-check item (hm-073) was re-read and re-reviewed on the new text. Set size
  195, layouts 16-18 items each.
- **Spot check by Claude (the user does no manual data work):** 40 random auto-accepted items
  compared with their model input (OCR text for scanned ones): 0 labels changed, 0 excluded
  (error rate 0/40). OCR damaged single values in several scanned items (e.g. hm-118 net
  amount, hm-136 notes block, hm-152 a quantity, hm-178 a unit price); as in set 1 the label stays
  the record.
- **L26 date split** (`nirajrajgor-1`, pypdf splits a right-aligned date containing "11"): only
  1 item was affected (hm-101, warning "2026. 06. 1"). Handled in the normal path: reviewed like a
  spot-check item (the input reads every date) and kept. Two more warning items (hm-130, hm-197,
  "value next to another label") got the same review and were kept, so the manifest counts 43
  reviewed (40 random + 3 flagged), 0 label changes. No change to the shared extraction code.
- **Leakage check passed** for `configs/data.yaml` and `configs/data_v2.yaml` with
  `test_external2` included: 0 shared records, labels or near duplicates.

## 2026-12-19 — v2 training data: pre-registered verdicts on external set 2

Seven runs on `test_external2` (195 invoices, 11 layouts unseen by both students, 106 scanned):
v1 arms `qwen3.5-2b_s<seed>_datefmt`, v2 runs `qwen3.5-2b_v2_s<seed>` (seeds 20261215-17) and the
teacher `teacher_gptoss120b_v2`. No output on set 2 was looked at before all seven were scored.
Numbers from `results/verdicts/v2.json` (`scripts/v2_verdict.py`); mean ± std over the 3 seeds.

**Pre-registered verdicts (SPEC §8, fixed 2026-12-16):**
- **Primary — Improvement shown.** Line-item F1, v2 minus v1 per matched seed: +0.050, +0.083,
  +0.055 (mean +0.063 ± 0.018); every 95% lower bound is above 0 (0.030, 0.060, 0.032).
- **Replication — shown for both arms.** Field-accuracy ratio to the teacher: v1 1.005 ± 0.006
  (lowest lower bound 0.983), v2 1.025 ± 0.004 (lowest lower bound 1.005); threshold 0.95.

**Absolute numbers on set 2** (generated from `results/verdicts/v2.json`, key `absolute`):

| | JSON valid | field acc. | line-item F1 | fully correct | consistency | hallucination | item VAT-rate acc. |
|---|---|---|---|---|---|---|---|
| v1 (3 seeds) | 1.000 ± 0.000 | 0.894 ± 0.005 | 0.853 ± 0.014 | 0.291 ± 0.019 | 0.532 ± 0.026 | 0.071 ± 0.005 | 0.852 ± 0.018 |
| v2 (3 seeds) | 0.998 ± 0.003 | 0.912 ± 0.004 | 0.915 ± 0.004 | 0.391 ± 0.016 | 0.841 ± 0.036 | 0.046 ± 0.003 | 0.933 ± 0.006 |
| teacher (1 run) | 0.974 | 0.890 | 0.901 | 0.256 | 0.728 | 0.052 | 0.872 |

**Secondary.** The gain is in the scanned half: scanned line-item F1 0.744 → 0.854, scanned
consistency 0.280 → 0.755, scanned fully correct 0.041 → 0.195; on clean PDFs the arms are close
(line-item F1 0.986 → 0.992). Targeted secondaries (`secondary.targeted` in `v2.json`; counts from
`results/error_analysis/` for all seven runs, exact, not sampled):

| set 2 | item VAT-rate acc. (all / scanned) | line VAT-rate mismatches (of 640 / 363 scanned lines) | "%" read as exemption code (invoices) | seller/buyer swaps (all / pdf / scanned) |
|---|---|---|---|---|
| v1 (3 seeds) | 0.852 ± 0.018 / 0.738 ± 0.031 | 95.0 ± 11.3 / 95.0 ± 11.3 | 11.7 ± 8.0 | 30.3 ± 3.2 / 11.7 ± 2.5 / 18.7 ± 1.5 |
| v2 (3 seeds) | 0.933 ± 0.006 / 0.882 ± 0.011 | 43.0 ± 4.0 / 43.0 ± 4.0 | 0.0 ± 0.0 | 37.7 ± 1.5 / 14.7 ± 1.5 / 23.0 ± 1.0 |
| teacher (1 run) | 0.872 / 0.782 | 82 / 79 | 1 | 31 / 10 / 21 |

All line VAT-rate mismatches are on scanned invoices (0 on PDFs for both students). Real-OCR
training roughly halved them and removed the "VAT percentage read as an exemption code" failure it
was built for (v1 seeds: 20, 11 and 4 invoices; v2: 0 in all three). **Seller/buyer swaps rose in
every v2 seed** (v1 29, 28, 34; v2 38, 39, 36), on PDFs and on scanned invoices alike: the
label-less letterhead layouts did not fix party roles and may have made them worse, and v2 now
swaps more often than the teacher (31). This is the main open weakness.
JSON validity: v2 produced one schema-invalid output (seed 20261217), v1 none.
Synthetic test (regression check): v2 minus v1 line-item F1 −0.0006 ± 0.0006, field accuracy
+0.001 ± 0.002 — no meaningful regression.

**Post hoc (not pre-registered, set 1 is the set the v2 data choices were made after):** on
`test_handmade` v2 minus v1 line-item F1 +0.041 ± 0.015, field accuracy +0.012 ± 0.008.

**Caveat on "students beat the teacher".** The ratios above 1 compare greedy students with one
T=1 teacher run that also has 5 schema-invalid outputs on set 2; the replication rule asks only
for ≥ 0.95, and the claim to report is "matches the teacher", not "beats it". Leakage checks for
set 2 passed for both training sets (0 shared records, labels or near duplicates).

**Val sanity (Task 5, not used for choices):** v2 on v1 val field accuracy 0.9997, line-item F1
0.9986 (v1: 0.9998 / 0.9991); on v2 val (with OCR rows) 0.9955 / 0.9949. The v2 val run uses a
copy named `val_v2.jsonl` because outputs are keyed by the data file's stem.

## 2026-12-23 — Phase 7: serving benchmarks and cost

Design: `docs/superpowers/specs/2026-12-22-phase7-benchmarks-design.md` (approved, criteria fixed
before running). Student: the v2 run `qwen3.5-2b_v2_s20261215` (Q8_0); all numbers from
`results/bench/summary.json` (`make bench`); tables below are `results/bench/summary.md` verbatim.

- **llama.cpp instead of vLLM on the GPU,** because vLLM does not install on Windows (2026-12-08).
  The GPU is the local RTX 3060 12 GB; one server start per run, `-np` = concurrency, 4,096 tokens
  per slot; warm-up from val, every timed call uncached.
- **"Laptop CPU" is this desktop:** Intel i7-7700 (4 cores, 2017), 32 GB RAM, llama.cpp with
  `-dev none -ngl 0 -t 4` (no GPU device; the CPU smoke test's server log showed no CUDA
  backend). Current laptop CPUs are usually
  faster, so these CPU latencies are a pessimistic stand-in.

**Criteria (design doc):**
- **Cost — met.** Student $0.042 per 1,000 invoices on a rented RTX 3060 at $0.17/h (throughput at
  concurrency 32, 1.12 invoices/s) vs the teacher's $1.86 at Groq list price: 2.3% (0.8% at the
  $0.062/h median rental price). Measured GPU board energy at concurrency 32: 25 Wh per 1,000.
- **Latency — not met.** On the same 50 invoices at concurrency 1 the student's p50 / p95 are
  3.65 s / 8.09 s, the teacher's 2.04 s / 4.35 s. The teacher runs on Groq's inference hardware
  and streams far more tokens per second than a 2020 consumer GPU, even though it writes ~3.2x
  more tokens (1,681 vs 519 per set-2 invoice, reasoning included). The student is cheaper, not
  faster.
- **Runs on CPU — met.** Both CPU runs completed all 50 invoices with valid JSON; field accuracy
  on those 50: Q8_0 0.888, Q4_K_M 0.893, GPU Q8_0 0.884 (greedy decoding differs slightly between
  backends). CPU latency p50 / p95: Q8_0 43.7 s / 94.9 s, Q4_K_M 29.1 s / 64.2 s per invoice —
  usable for batch or one-off documents, not interactive.

**Accuracy impact (3 seeds, variant minus shipped Q8_0 + JSON schema, paired bootstrap):**
Q4_K_M costs ~0.3 points of field accuracy and ~0.5-0.8 points of line-item F1, with no seed's
95% interval on field accuracy excluding 0; decoding without the JSON schema loses ~1% JSON
validity (every seed) and moves field accuracy by at most 0.6 points, in both directions. Constrained decoding
stays on; Q4_K_M is a fair choice for the CPU, where it is 1.5x faster.

| run | items | concurrency | throughput /s | p50 s | p95 s | p50 s (50) | p95 s (50) |
|---|---|---|---|---|---|---|---|
| cpu_q4km_c1 | 50 | 1 | 0.029 | 29.06 | 64.18 | 29.06 | 64.18 |
| cpu_q8_c1 | 50 | 1 | 0.019 | 43.66 | 94.94 | 43.66 | 94.94 |
| gpu_q8_c1 | 195 | 1 | 0.236 | 3.68 | 7.79 | 3.65 | 8.09 |
| gpu_q8_c32 | 195 | 32 | 1.120 | 23.34 | 47.33 | 25.23 | 47.58 |
| gpu_q8_c8 | 195 | 8 | 0.860 | 7.88 | 17.18 | 7.96 | 17.50 |
| teacher_c1 | 50 | 1 | 0.417 | 2.04 | 4.35 | 2.04 | 4.35 |

| cost per 1,000 invoices | USD |
|---|---|
| teacher (API list price) | 1.8636 |
| student, rented GPU at $0.17/h | 0.0422 |
| student, rented GPU at $0.062/h | 0.0154 |

| variant / set | seeds | Δ JSON valid | Δ field acc. | Δ line-item F1 | Δ fully correct |
|---|---|---|---|---|---|
| q4km/test_external2 | 3 | 0.0000 ± 0.0000 | -0.0030 ± 0.0009 | -0.0053 ± 0.0023 | -0.0171 ± 0.0207 |
| q4km/test_handmade | 3 | 0.0000 ± 0.0052 | -0.0024 ± 0.0026 | -0.0079 ± 0.0034 | -0.0207 ± 0.0187 |
| nojson/test_external2 | 3 | -0.0120 ± 0.0078 | -0.0032 ± 0.0023 | 0.0011 ± 0.0017 | -0.0034 ± 0.0029 |
| nojson/test_handmade | 3 | -0.0104 ± 0.0052 | 0.0041 ± 0.0016 | 0.0008 ± 0.0008 | -0.0017 ± 0.0030 |

## 2026-12-23 — Tax-number repair from the NAV county code: not adopted

Design `docs/superpowers/specs/2026-12-23-taxfix-design.md` (criteria fixed before any test-set
run), plan `docs/superpowers/plans/2026-12-23-taxfix.md`. A deterministic post-processing rule
swaps the two tax numbers when both contradict their own party's address (postal code → NAV
county code, table from the Magyar Posta postcode file + Wikidata, `make postal-county`) and both
fit after the swap. Applied the same way to the teacher and all six students (`make taxfix-all`);
numbers below are `results/taxfix/summary.md` verbatim (`scripts/taxfix_report.py`).

- **Val (development):** the students cross no tax numbers on val, so the rule never fires. On
  gold val invoices it never fires either, and after the two tax numbers are crossed on purpose it
  swaps back most of them with no wrong swap (gold-check lines below).
- **External set 2 (post-hoc, where the defect was found): shown.** Every v2 seed gains field
  accuracy with the interval above 0, and the student/teacher ratio rises when both are repaired.
- **Synthetic test (control): no change** (the rule never fires there).
- **Set 1, handmade (control): regression.** The rule makes correct tax numbers wrong on 5–7
  invoices per v2 seed, and two seeds' intervals lie entirely below 0. Diagnosis: on these layouts
  the model often crosses the **addresses** instead of the tax numbers (parenthesised column, an
  exact-match lower bound). Seen from the output, "tax numbers crossed" and "addresses crossed"
  are the same inconsistency, and the rule trusts the addresses.

**Decision:** the pre-registered control failed, so the repair is not part of the shipped
pipeline and the raw numbers stay the headline. The rule is not changed after seeing set 1:
tuning it there would turn a control into a training set. What it does show: the tax-number /
address consistency check finds a real error on both sets, but cannot say which field is wrong.
A later version could flag the inconsistency instead of swapping, or decide with a second cue
(e.g. which address the bank account or the letterhead sits next to); judging that needs a new
independent set.

| run / set | n | correct | wrong (addresses crossed) | neutral | tax swaps before → after | Δ field accuracy [95% CI] |
|---|---|---|---|---|---|---|
| teacher_gptoss120b_v2/test | 500 | 0 | 0 (0) | 0 | 1 → 1 | +0.0000 [+0.0000, +0.0000] |
| teacher_gptoss120b_v2/test_handmade | 193 | 1 | 4 (4) | 0 | 27 → 30 | -0.0031 [-0.0073, +0.0005] |
| teacher_gptoss120b_v2/test_external2 | 195 | 6 | 2 (1) | 0 | 32 → 28 | +0.0026 [-0.0015, +0.0067] |
| qwen3.5-2b_v2_s20261215/test | 500 | 0 | 0 (0) | 0 | 0 → 0 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_v2_s20261215/test_handmade | 193 | 0 | 5 (3) | 0 | 23 → 28 | -0.0036 [-0.0073, -0.0010] |
| qwen3.5-2b_v2_s20261215/test_external2 | 195 | 14 | 0 (0) | 0 | 31 → 17 | +0.0115 [+0.0056, +0.0182] |
| qwen3.5-2b_v2_s20261216/test | 500 | 0 | 0 (0) | 0 | 0 → 0 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_v2_s20261216/test_handmade | 193 | 1 | 7 (4) | 0 | 23 → 29 | -0.0052 [-0.0104, -0.0010] |
| qwen3.5-2b_v2_s20261216/test_external2 | 195 | 18 | 1 (1) | 0 | 40 → 23 | +0.0138 [+0.0077, +0.0210] |
| qwen3.5-2b_v2_s20261217/test | 500 | 0 | 0 (0) | 0 | 1 → 1 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_v2_s20261217/test_handmade | 193 | 3 | 7 (6) | 0 | 22 → 26 | -0.0036 [-0.0093, +0.0021] |
| qwen3.5-2b_v2_s20261217/test_external2 | 195 | 14 | 4 (2) | 0 | 33 → 23 | +0.0072 [+0.0010, +0.0138] |
| qwen3.5-2b_s20261215_datefmt/test | 500 | 0 | 0 (0) | 0 | 3 → 3 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_s20261215_datefmt/test_handmade | 193 | 3 | 6 (4) | 0 | 23 → 26 | -0.0031 [-0.0073, +0.0010] |
| qwen3.5-2b_s20261215_datefmt/test_external2 | 195 | 11 | 2 (1) | 0 | 32 → 23 | +0.0059 [+0.0000, +0.0115] |
| qwen3.5-2b_s20261216_datefmt/test | 500 | 0 | 0 (0) | 0 | 1 → 1 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_s20261216_datefmt/test_handmade | 193 | 3 | 2 (2) | 0 | 23 → 22 | +0.0005 [-0.0026, +0.0041] |
| qwen3.5-2b_s20261216_datefmt/test_external2 | 195 | 6 | 1 (1) | 0 | 32 → 27 | +0.0036 [+0.0005, +0.0077] |
| qwen3.5-2b_s20261217_datefmt/test | 500 | 0 | 0 (0) | 0 | 0 → 0 | +0.0000 [+0.0000, +0.0000] |
| qwen3.5-2b_s20261217_datefmt/test_handmade | 193 | 1 | 5 (5) | 0 | 21 → 25 | -0.0036 [-0.0078, +0.0000] |
| qwen3.5-2b_s20261217_datefmt/test_external2 | 195 | 13 | 2 (0) | 0 | 32 → 21 | +0.0069 [+0.0018, +0.0123] |

- **primary_set2_post_hoc**: shown (every v2 seed: field accuracy (taxfix - raw) 95% CI lower bound > 0)
- **control_test**: no regression (regression if any v2 seed's field-accuracy interval lies entirely below 0)
- **control_test_handmade**: regression (regression if any v2 seed's field-accuracy interval lies entirely below 0)
- student/teacher field accuracy, set 2, raw: 1.025 ± 0.004
- student/teacher field accuracy, set 2, both_repaired: 1.034 ± 0.003
- wrong repairs, all runs and sets: 48
- gold check data/val/val.jsonl: fired on gold 0/500; after crossing repaired 290/380, wrongly 0
- gold check data/v2/val/val_v2.jsonl: fired on gold 0/500; after crossing repaired 290/380, wrongly 0

_External set 2 is where the defect was found: its result is post-hoc, not a pre-registered test. Set 1 and the synthetic test are controls._

_Our records follow the NAV county rule by construction; on real invoices it holds for most companies but not all (e.g. after a seat move), so these gains are an upper bound._
