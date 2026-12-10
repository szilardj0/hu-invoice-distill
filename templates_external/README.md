# External templates (test set only)

Third-party invoice templates used **only** by the external-template test set
(`src/hu_invoice/handmade/fill.py`, SPEC §5.3). The training renderers never read this directory
(`tests/test_handmade_fill.py::test_training_renderers_never_read_external_templates`).

One directory per template:

```
templates_external/<template_id>/
    template.html | template.docx | template.xlsx   exactly one
    SOURCE.md                                        origin URL, commit, license, what was changed
    (assets the HTML references, e.g. a logo)
```

Adapting a template: keep its layout and styling; translate its labels to Hungarian; replace its
sample values with Jinja tags from the context below; remove links to remote fonts or images so
exports work offline and stay reproducible. Templates whose license does not allow
redistribution (e.g. Office gallery templates) are kept locally and git-ignored; their
SOURCE.md is committed so the set can be rebuilt.

Context (all values are display strings, already formatted; `None` = leave the field off):

| Name | Content |
|---|---|
| `title`, `invoice_number`, `currency` | e.g. "Számla", "SZ-2026/00042", "Ft" |
| `issue_date`, `delivery_date`, `due_date`, `payment` | may be `None` |
| `seller`, `buyer` | `name`, `address`, `address_lines`, `tax_number`, `eu_vat_number`, `bank_account` |
| `items` | list of `no`, `description`, `quantity`, `unit`, `unit_price`, `vat_rate`, `net`, `vat`, `gross` |
| `total_net`, `total_vat`, `total_gross` | |
| `notes` | legally required notes, printed word for word |
| `base_href` (HTML only) | URL of the template directory, for `<base href>` |

DOCX: docxtpl syntax (`{%tr for item in items %}` for table rows). XLSX: Jinja in cells; the one
row mentioning `item.` is repeated per line item.
