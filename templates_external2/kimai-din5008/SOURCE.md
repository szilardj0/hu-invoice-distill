# kimai-din5008

- Origin: https://github.com/kimai/invoice-templates, commit 7c99b6a82f53e824cc0a318537eaa282ebe1f044, `din5008-invoice/din5008-invoice.pdf.twig`
- License: MIT (see LICENSE in this directory)
- Changes: Twig rewritten as Jinja by hand; labels translated to Hungarian. The mPDF page
  header (seller name band, fold and hole marks) and footer (seller address, tax
  numbers, bank account), which sit in an HTML comment that a browser never shows,
  are fixed elements; mPDF's page margins (90 mm on the first page, 45 mm after,
  30 mm at the bottom) are a repeating table header/footer on a zero-margin page; the
  address window and details block, absolutely positioned in mPDF, are side by side
  in the flow so a longer details list cannot run into the title. The footer's
  contact column holds the tax numbers (the schema has no contact data); the page
  number (mPDF-only) and the logo slot are dropped; tax rows per rate become one VAT
  total row. Styles are the template's own.
