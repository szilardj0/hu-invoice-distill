# Design decisions

Short log of non-obvious choices and why. Newest at the bottom.

## 2026-12-08 — Phase 0: repo setup

- **Python 3.12 pinned in `.python-version`** (`requires-python >=3.11`). 3.12 is the newest version the GPU stack (PyTorch, vLLM, Unsloth) supports reliably; CI also tests 3.11 so the declared floor stays honest.
- **Heavy ML dependencies are optional extras, added in the phase that needs them.** Phase 0 installs only the core (Pydantic, Typer, PyYAML) plus dev tools, so `make setup` is fast, works on Windows/CPU, and CI stays cheap. vLLM does not install on Windows, so it will live in a separate `serve-gpu` extra.
- **Makefile targets for later phases exist now and fail loudly** ("not implemented yet (Phase N)"), so the command list in CLAUDE.md is complete from day one and nothing silently does nothing.
- **`docs/SPEC.md`** is the spec's home (it started in the repo root; CLAUDE.md refers to `docs/SPEC.md`).

## 2026-12-08 — Phase 1: Hungarian domain rules checked against official sources

Sources:
- **NAV Online Számla 3.0 interface specification (EN, edition 2026-02-12)**, from NAV's official repo
  [nav-gov-hu/Online-Invoice](https://github.com/nav-gov-hu/Online-Invoice), `docs/API docs/en/`.
  §4.1 (county codes), the `vatRate` value sets, and `VatCodeType [1-5]`.
- **35/2017. (XII. 14.) MNB rendelet, 1. melléklet 1. pont** (bank account check digits),
  [njt.jog.gov.hu](https://njt.jog.gov.hu/jogszabaly/2017-35-20-2C), consolidated text dated 2026-01-31.

Findings, with corrections to SPEC §4:
- **VAT rates:** NAV accepts 27 %, 18 %, 5 % and 0 %. No rate change in 2026.
- **Tax number county codes:** SPEC listed {02–20, 22, 41–44, 51}. That is **wrong**. NAV §4.1 gives
  02–20 for companies, **22–40 for sole proprietors** (same counties), 41–44 for Budapest/Pest and
  large taxpayers, and 51 for exclusive competence. Valid set: **02–20, 22–44 and 51** (01 and 21 are unused).
- **Tax number VAT code (9th digit):** 1–5, matching NAV's `VatCodeType`.
- **Törzsszám check digit:** weights 9,7,3,1,9,7,3 over digits 1–7; check = (10 − sum mod 10) mod 10.
  NAV checks this "CDV" but doesn't publish the formula. Verified by hand against the published tax
  numbers of several large public companies (not committed, per golden rule 2).
- **Bank account (pénzforgalmi jelzőszám):** SPEC said "each 8-digit block has a check digit". That is
  **wrong for 3×8**. The decree: digit 8 checks digits 1–7; in 2×8 form digit 16 checks 9–15; in 3×8
  form **digit 24 checks 9–23 and digit 16 is free**. Weights 9,7,3,1 repeating from the left;
  check = 10 − (sum mod 10), with 10 → 0.
- **IBAN:** HU + 2 check digits + 24 digits, ISO 7064 mod-97. A 2×8 account is right-padded with
  8 zeros (decree point 2 c).

## 2026-12-08 — Phase 1: schema and validator design

- **VatRate uses NAV's full code set** (user-approved change to SPEC §3): `"EU"` split into
  EUFAD37 / EUFADE / EUE; KBAUK, EAM, NAM, ATK and HO added. `FAD` stays for domestic reverse
  charge, which NAV marks with a flag rather than a code but invoices print as "FAD".
- **Money is a JSON number, never a string.** Pydantic writes `Decimal` as a string by default.
  The `Money` type writes whole amounts as ints (`90600`) and others as floats; Pydantic reads
  JSON floats back via `str()`, so round trips are exact. The JSON schema says `"number"` so
  vLLM's constrained decoding can't emit strings. Extra fields are rejected (`extra="forbid"`).
- **Validators check values, not formatting:** `-` or space between groups is accepted.
  Canonical formatting belongs in `normalize.py`.
- **Beyond SPEC §4:** (a) each line's VAT must match its rate code (percentages: net × rate;
  every other code: 0), which catches a wrong extracted rate; (b) a HU IBAN must also embed a valid
  domestic account, not just pass mod 97; (c) non-HU EU VAT numbers get a format check only,
  since their checksums vary by country.
- **Tolerances:** 1 HUF (0.01 EUR/USD) per line. Total checks allow that much per line, so a
  2-line HUF invoice may be off by 2. Changing one total usually trips two checks (e.g.
  `total_vat` and `total_gross`); tests expect both, rather than hiding one.
- **Delivery date window: ±90 days around the issue date.** A sanity bound for catching swapped
  or misread dates, not a legal rule (advance and periodic invoices can legitimately differ).
- **Number parsing follows Hungarian convention:** a lone comma is always decimal (`1,234` =
  1.234) and a dot followed by exactly three digits is a thousands separator (`1.234` = 1234).
  A lone dot not followed by three digits is decimal (`12.5`, from machine exports); with both
  separators, the last one is decimal. Written precision is kept (`1 234,50` → `1234.50`).
- **Dates are parsed year-first only** (`2026.12.08.`, `2026. december 8.`, ISO). Day-first
  `08.12.2026` is rejected rather than guessed. Month matching ignores accents to survive OCR noise.
- **String comparison keeps accents** (`normalize_text`): ő vs ö is a real error in a name,
  not noise. Only case, whitespace and Unicode composition are normalized.
- **Coverage is enforced:** `make test` runs with branch coverage and fails below 95 %
  (Phase 1 ends at 100 %).
