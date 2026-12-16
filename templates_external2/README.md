# External templates, set 2 (test set only)

Third-party invoice templates used **only** by the second external-template test set
(`configs/external2.yaml`, set name `test_external2`, data in `data/external2/`). They are
different from the ones in `templates_external/` so that set 2 is an independent check. The
training renderers never read this directory
(`tests/test_handmade_fill.py::test_training_renderers_never_read_external_templates`).

The structure and the rules are the same as in `templates_external/README.md`: one directory per
template with exactly one `template.html | template.docx | template.xlsx`, a `SOURCE.md` (origin
URL, commit, license, what was changed), and the assets the HTML references. Adapting a template,
the context for the Jinja tags and the license handling are described there.

Repositories downloaded to find templates go to `.cache/external2_downloads/<owner>__<repo>/`
(git-ignored) and are treated as untrusted data: nothing from them is run.

## Candidates and selection log

Step 1 (metadata only, 2026-12-16): read through the GitHub API (`gh api repos/<owner>/<repo>`,
`.../commits/<branch>`, `.../git/trees/<branch>?recursive=1`); nothing was cloned or downloaded.
"Size" is the API `size` (KB, whole repository including history; a `--depth 1` clone is
smaller). None of the eight is the same repository as any of the 22 templates already used in
`templates_external/` (those come from anvilco, Inambe, invoiceninja/designs, sparksuite,
tahirtaous and the Microsoft Office gallery). "Layouts" is a count judged from file names and
paths only; the real near-copy check (selection rule b) happens after the download.

| # | Repository | License | Branch @ head commit | Size (KB) | Candidate template files (bytes) | Layouts (by names) |
|---|---|---|---|---|---|---|
| 1 | kimai/invoice-templates | MIT | main @ 7c99b6a82f53e824cc0a318537eaa282ebe1f044 | 1566 | `din5008-invoice/din5008-invoice.pdf.twig` (13489); `grouped-by-projects/grouped-by-projects.pdf.twig` (21648); `html-example/invoice.html.twig` (7820); `nz-pdf/nz-invoice.pdf.twig` (7334); `nz-pdf/nz-invoice-no-desc.pdf.twig` (7129); `docx-company/company-en.docx` (8968); `docx-company/company-he.docx` (20879); `docx-project/project-en.docx` (25560); `xlsx-letter-de/xlsx-letter.xlsx` (17033); `xlsx-simple/spreadsheet.xlsx` (5685); `oo-spreadsheet/open-spreadsheet.ods` (18571). Not invoice layouts: `data-transfer/*.twig`, `export/export.csv`, `xrechnung/xrechnung-2_2_0.xml.twig` | up to 9: 4 Twig (nz has a no-description variant), 2 DOCX (company-he is a translation), 2 XLSX, 1 ODS |
| 2 | Keleo/kimai2-invoice-templates | MIT | master @ e709a0aeae11e635564c369b34d463bc9e6246cf | 39 | none (only LICENSE, README.md, .gitignore; the repository is archived, the templates moved to kimai/invoice-templates) | 0 |
| 3 | nirajrajgor/html-invoice-templates | MIT | master @ a841e79e53bc46ba7e4ca1d70ffc9d33fa04dce9 | 1809 | `invoice1/invoice1.html` (13912) + `invoice1.css` (8648); `invoice2/invoice2.html` (15670) + `invoice2.css` (9501); `invoice3/invoice3.html` (13321) + `invoice3.css` (9073); each with `Acme.png` (1990). Not templates: `index.html` (gallery page), `assets/*.jpg` (previews, ~1.7 MB) | 3 |
| 4 | barbosa89/invoice-template | MIT | master @ 0f7e9d66908b2c422821d408837240af81a199a3 | 389 | `invoice.bs3.html` (17976); `invoice.bs4.html` (15115); `invoice.bs5.html` (14451); `index.html` (11383); images `images/hj.png`, `images/qr.png`, preview `invoice.png` (311330) | 1 (the bs3/bs4/bs5 files look like one design on three Bootstrap versions) |
| 5 | Invoicebus/html-invoice-generator | MIT | `master` @ e1a2060d76c8d9e03d3904d59592ad685659c1d6 | 1089 | `src/template/template.html` (5200) + `template.scss` (4679), `print.css` (1206), `mobile.scss` (1857); six colour themes `src/template/themes/_alice, _cananista, _elegance, _modesta, _morelo, _onyx .scss` (161 each); sample data `src/template/data.js` (4488). The rest (`src/js`, `src/libs`, `src/fonts`, `Gruntfile.js`, ~4 MB) is the generator app | 1 (six colour themes of one layout) |
| 6 | FlowPayroll/flowpayroll-freelancer-invoice-templates | MIT | main @ adfcf5fdbf95b96e9be9c842f08f10f9d8d78dba | 12 | `templates/invoice-template.html` (4006); Markdown only (not HTML): `invoice-template.md`, `hourly-invoice-template.md`, `usdt-crypto-invoice-template.md` | 1 |
| 7 | sahrullahh/invoice-template-html | MIT | master @ bed831938f89cc8f284559cff3e215380799c20c | 56 | `index.html` (3225) and `invoice-production/invoice.html` (3225, same size, likely a copy); CSS `assets/css/invoice.css` (5039), SCSS sources; `assets/image/tampsh.png` (1295) | 1 |
| 8 | vinay20045/simple-invoice-template | MIT | master @ f22d128f1cb1b3dce35e08ad623282ed8df52808 | 6 | `make_invoice.html` (17452, single file) | 1 |

Layout upper bound by names: 9 + 0 + 3 + 1 + 1 + 1 + 1 + 1 = 17; the realistic count after the
near-copy check and the "fillable and exportable offline" check is lower. Office-format files
in repo 1 (DOCX/XLSX/ODS) are already in the GitHub repository, so they need no manual saving.

### Requested downloads (waiting for the user's permission, nothing fetched yet)

Each is `git clone --depth 1 https://github.com/<repo>.git .cache/external2_downloads/<owner>__<repo>/`
(whole shallow clone, git-ignored, treated as untrusted data, no code run). Sizes are the API upper
bound (full history); the working tree is smaller.

1. kimai/invoice-templates: whole shallow clone, at most 1566 KB (working tree about 1.5 MB, mostly screenshots).
2. Keleo/kimai2-invoice-templates: not requested (no templates; archived).
3. nirajrajgor/html-invoice-templates: whole shallow clone, at most 1809 KB (about 1.7 MB are preview JPGs).
4. barbosa89/invoice-template: whole shallow clone, at most 389 KB.
5. Invoicebus/html-invoice-generator: whole shallow clone, at most 1089 KB (about 3 MB working tree incl. fonts is not expected to be larger than the API size; only `src/template/` is relevant).
6. FlowPayroll/flowpayroll-freelancer-invoice-templates: whole shallow clone, at most 12 KB.
7. sahrullahh/invoice-template-html: whole shallow clone, at most 56 KB.
8. vinay20045/simple-invoice-template: whole shallow clone, at most 6 KB.

Total for repos 1 and 3 to 8: at most 3361 KB (about 3.3 MB). Including the archived Keleo
repository (39 KB, no templates, not requested): 3400 KB.
