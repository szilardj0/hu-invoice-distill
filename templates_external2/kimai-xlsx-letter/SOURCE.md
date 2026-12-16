# kimai-xlsx-letter

- Origin: https://github.com/kimai/invoice-templates, commit 7c99b6a82f53e824cc0a318537eaa282ebe1f044, `xlsx-letter-de/xlsx-letter.xlsx`
- License: MIT (see LICENSE in this directory)
- Changes: `${...}` placeholders and formulas replaced by Jinja cells, German text translated;
  the cost summary (Arbeitslohn / Km-Pauschale / Sachkosten / Gesamt) shows net,
  VAT, payment method and gross total; the itemised list (Einzelnachweise) shows
  description, quantity, unit price, VAT rate, VAT amount / gross, net (the merged
  activity column D:E is split, as item rows are repeated); the hidden helper
  column G is emptied; print area set and the sheet fitted to one page wide
  (scripts/adapt_external2_templates.py). Cell layout and fonts are the template's
  own.
