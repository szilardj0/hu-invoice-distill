# kimai-xlsx-simple

- Origin: https://github.com/kimai/invoice-templates, commit 7c99b6a82f53e824cc0a318537eaa282ebe1f044, `xlsx-simple/spreadsheet.xlsx`
- License: MIT (see LICENSE in this directory)
- Changes: `${...}` placeholders replaced by Jinja cells; the label/value head gets rows for
  the tax numbers, delivery and due date, payment method and currency in the same
  pattern; the 10-column time-sheet table becomes 9 item columns; net, VAT and gross
  totals and the notes go below the items (where the ODS version of the same
  template has its totals); sheet renamed Munka1 and the page footer translated (the
  header prints the sheet name); printed landscape, fitted to one page wide
  (scripts/adapt_external2_templates.py). Fix after the first set-2 build: the buyer
  address moved from the cell next to the buyer name to its own row (the extractor
  glued the two), and columns B (descriptions, names), E and F were widened so long
  names and item descriptions are not cut or split mid-word.
