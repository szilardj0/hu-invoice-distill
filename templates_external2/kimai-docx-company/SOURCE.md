# kimai-docx-company

- Origin: https://github.com/kimai/invoice-templates, commit 7c99b6a82f53e824cc0a318537eaa282ebe1f044, `docx-company/company-en.docx`
- License: MIT (see LICENSE in this directory)
- Changes: `${...}` placeholders replaced by docxtpl tags of the shared context, English text
  translated (salutation and closing lines included), the item row made a docxtpl
  row loop; payment terms hold due date, payment method, currency and notes
  (scripts/adapt_external2_templates.py). Layout, fonts and tables are the
  template's own.
