# Tax-number repair from the NAV county code — design

Status: draft for approval, 2026-12-23. Short design (small change, no retraining).

## Why

The main weakness after v2 is "seller and buyer swapped" (37.7 ± 1.5 invoices on external set 2,
teacher 31). The diagnosis (2026-12-23, on existing predictions) found:

- Most student "swaps" are not party swaps. In 21–26 cases per v2 seed the names are right and
  only the two tax numbers are crossed; whole-party swaps are 8–13 per seed.
- Cause: the two-column party block (buyer left, seller right) is flattened into text, so both
  `Adószám:` lines end up on one row or interleaved by OCR. Two templates (L31, L22) hold most cases.
- Teacher and students fail on the same invoices: 14 are swapped by the teacher and all six
  students. Gold labels are right.
- The EU VAT number is no help: whenever it is present, the model moves it together with the wrong
  tax number (all 4–7 cases per seed).

A Hungarian tax number ends in the territorial code of the tax authority (NAV), which follows the
company's registered seat: 02–20 for the counties, +20 for sole traders, 41–43 Budapest, 44 and 51
for large taxpayers. That code, checked against the party's address, says which tax number belongs
to whom, regardless of how the text was laid out.

## Goal, non-goals, anti-goal

- **Goal:** fix crossed tax numbers with a deterministic check, no GPU, no new training.
- **Non-goals:** whole-party swaps (names), prompt or schema changes, retraining.
- **Anti-goal:** a rule that changes correct predictions. Hence the rule acts only when the evidence
  is complete on both sides.

## Approaches considered

1. **County code vs postal code (chosen).** Domain rule, needs a postal code → county table.
2. EU VAT number as the cue: rejected, the model swaps it along (above).
3. Retraining with more two-column layouts: rejected for now, ~11 GPU hours, and the v2 letterhead
   layouts made exactly this error more frequent.
4. County table from the generator's 29 towns: rejected, it would only work on our own data.
5. Hand-written postal prefix table: rejected, not verifiable.

## Reference data

- Magyar Posta postcode table, `Iranyitoszam-Internet_uj.xlsx` (posta.hu, last modified 2026-11-18,
  sha256 `e467fa31…08304744`): postal code → settlement. Not committed (stays in git-ignored
  `data/reference/posta/`).
- Wikidata (CC0), query `data/reference/wikidata/query.rq`: settlement → county, 3,177 items with a
  KSH code; only the Budapest districts have no county (correct).
- Join on settlement name (Hungarian settlement names are unique): 3,154 Posta settlements, one
  without a match (`Bedő`, to be resolved), 2,800 postal codes, **none maps to more than one
  county**. All 29 generator towns agree with the joined table.
- The derived table (postal code → NAV county code, Budapest = 41–43) is committed as package data
  `src/hu_invoice/resources/postal_county.json`, rebuilt by `scripts/build_postal_county.py`
  (`make postal-county`), which records both sources' sha256 and date.

## The rule

Pure function in `src/hu_invoice/postprocess.py`, on a parsed prediction (dict):

1. For seller and buyer, read the postal code from the address (the 4-digit number before the
   town) and look up the allowed codes: county `c` → {c, c+20}; Budapest → {41, 42, 43} (the three
   Budapest directorates serve companies and sole traders alike); unknown → no action.
2. Read each tax number's last two digits (only for a format-valid tax number). 44 and 51 → no action.
3. Swap the two tax numbers only if **both** are inconsistent with their own party's address and
   **both** become consistent after the swap. An EU VAT number moves with the tax number whose
   first 8 digits it carries.
4. Nothing else changes (names, addresses, accounts, items).

Applied the same way to every model's predictions (teacher, v1, v2): `scripts/apply_taxfix.py
--run-id X` writes `results/X_taxfix/` (predictions + run file), scored and compared with the
existing `hu_invoice.infer score` and `make compare`. Target `make taxfix`.

## Evaluation, fixed before any test-set run

Development and debugging on val only. Then, once:

- **External set 2 — post-hoc** (the defect was found there; reported as such, not as a
  pre-registered test). Success: for every v2 seed the paired-bootstrap 95% interval of
  field accuracy (taxfix − raw) lies above 0. Also reported: tax-number swaps before/after, and
  **wrong repairs** (a correct tax pair made wrong), per seed.
- **Controls — set 1 (handmade) and the synthetic test:** success if no seed's interval lies
  entirely below 0; wrong repairs reported.
- **Teacher** repaired too; the student/teacher ratio is recomputed with both repaired, so the
  comparison stays like for like. Raw numbers stay the headline; repaired numbers are an extra row.
- **Caveat stated with the results:** our records follow the county rule by construction; on real
  invoices it holds for most companies but not all (e.g. a recent seat move), so the gain measured
  here is an upper bound.

## Left to the builder

Postal code parsing details (OCR-damaged codes simply give no action), the `Bedő` match, test
cases (hand-built dicts for: crossed pair fixed, one side unknown → unchanged, already correct →
unchanged, large taxpayer → unchanged, EU VAT moved along).
