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

### Requested downloads (approved by the user and done on 2026-12-16, see below)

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

### Downloads (Step 2, 2026-12-16)

The user approved the seven shallow clones above (Keleo was not requested). Each was cloned with
`git clone --depth 1` into `.cache/external2_downloads/<owner>__<repo>/`; every head commit is the
one recorded in Step 1. Working-tree sizes without `.git`: kimai 1905 KB, nirajrajgor 1817 KB,
barbosa89 489 KB, Invoicebus 3708 KB, FlowPayroll 37 KB, sahrullahh 117 KB, vinay20045 32 KB.
Nothing from the clones was run; files were only read (Python with `-I`, scripts outside the
download folder).

### Selection log (Step 3, round 1)

Rule (fixed in the design spec before downloading): (a) an invoice layout; (b) not a near copy
of any of the 22 templates in `templates_external/` (including the unused `word4`, `excel3`) or
of an already accepted one; (c) permissive license; (d) fillable and exportable offline. Applied
in the candidate order of the table above, stop at 12. For (b), set 1 was compared from one
rendered export per template (`word4` and `excel3` from their unfilled originals) and the
candidates from their screenshots or markup. "Near copy" is read as set 1 read it when it set
`word4` and `excel3` aside: the same blocks in the same places with the same distinctive design
features and table shape, differing only in styling or wording. Sharing a generic convention
(parties side by side above an item table, or the German letter convention of recipient left and
details right) is not enough. For (d), styling that is not in the repository and would have to be
downloaded or built counts as not exportable offline; a remote font, a remote logo or a barcode
script may be dropped, since the layout does not depend on them (as in set 1). All candidates are
MIT, so (c) never decides.

| # | Candidate | Decision | Reason |
|---|---|---|---|
| 1 | kimai `din5008-invoice/din5008-invoice.pdf.twig` | accept | (a) yes. (b) DIN 5008 letter: header band with the seller's name, address window with a small sender line above the recipient, right-aligned "label: value" details beside it, title, 5-column item table (Pos., description, unit price, quantity, total) with the totals in its footer, 3-column page footer (address, contact, bank). No set-1 template has the address window or the 3-column footer (closest: `invoiceninja-modern`, whose band holds the details and whose footer is one band). (d) HTML with inline CSS; the mPDF page header and footer sit in an HTML comment and must become ordinary elements for Edge; Twig translated to Jinja by hand. |
| 2 | kimai `grouped-by-projects/grouped-by-projects.pdf.twig` | reject | (b) near copy of #1: the same address window with sender line, the same details block, CSS classes, positions and fold marks; it differs in the header rule and in grouping items under project headings, which a flat item list does not use. |
| 3 | kimai `html-example/invoice.html.twig` | reject | (d) its whole stylesheet is `encore_entry_css_source('invoice')`, built by the Kimai application and not in the repository. |
| 4 | kimai `nz-pdf/nz-invoice.pdf.twig` | reject | (d) the same: stylesheet `encore_entry_css_source('invoice-pdf')` from the Kimai build, not in the repository. |
| 5 | kimai `nz-pdf/nz-invoice-no-desc.pdf.twig` | reject | (b) variant of #4 (only the item text differs) and (d) as #4. |
| 6 | kimai `docx-company/company-en.docx` | accept | (a) yes. (b) Word letter: seller name in the page header, recipient with VAT ID left and Date / Service date / Invoice number / VAT ID right in one table, title, two salutation lines, 4-column item table (description, quantity, unit price, total) with net / tax / total rows, payment terms, 2-column page footer (address, bank account). Closest is #1 (same letter convention) but it has no address window, sender line, header band or 3-column footer, and it has the salutation; closest in set 1 is `word2`, which has no recipient/details pair and a bordered grid. A close call, logged as such. (d) DOCX through Word; `${...}` placeholders become docxtpl tags. |
| 7 | kimai `docx-company/company-he.docx` | reject | (b) the Hebrew translation of #6 (same layout). |
| 8 | kimai `docx-project/project-en.docx` | accept | (a) yes. (b) title left and date right over a rule in the page header, To / From columns with VAT IDs, a 3-column info row (invoice number, due date, account / contact / bank account), project line, 6-column table (date, activity, description, unit price, quantity, total) with subtotal / tax / total, payment terms and page number in the footer. Not like `word2` (seller alone on top, buyer and payment columns, 4-column grid) or the HTML templates of set 1. (d) DOCX through Word. |
| 9 | kimai `xlsx-letter-de/xlsx-letter.xlsx` | accept | (a) yes (a letter invoice). (b) spreadsheet letter: sender name, recipient left and date / period / number right, title, salutation, a cost summary block instead of an item table, closing sentences, footer with address and bank, then the itemised list ("Einzelnachweise") below the footer. Unlike `excel1`-`excel4` (styled forms with the item table in the middle) and unlike #1/#6 (summary before the items, items after the footer). (d) XLSX through Excel; formulas become Jinja values. |
| 10 | kimai `xlsx-simple/spreadsheet.xlsx` | accept | (a) yes. (b) unstyled sheet: labels in column A and values in B (customer, from, date, service date, invoice, bank account), title, 10-column item table on the grid. Nothing in set 1 is an unstyled sheet. (d) XLSX through Excel. |
| 11 | kimai `oo-spreadsheet/open-spreadsheet.ods` | reject | (b) near copy of #10 (same rows and columns; adds three total rows). |
| 12 | nirajrajgor `invoice1/` | (d) not met as published | (a) yes. (b) would pass: buyer top left, seller with logo top right, then a 2-column lower part (invoice number left, item table and terms right), contact footer bar. (d) its grid, tables and type base come from Bootstrap 3.3.7 on maxcdn (`<link ... bootstrap.min.css>`), which is not in the repository; without it the columns stack. Open question, see below. |
| 13 | nirajrajgor `invoice2/` | (d) not met as published | (a) yes. (b) would pass: buyer left and seller right on a grey top, title and date, 4-column task table (description, rate, hours, total), subtotal + tax band with a dark total box, contact footer; unlike #12 and set 1. (d) as #12. |
| 14 | nirajrajgor `invoice3/` | (d) not met as published | (a) yes. (b) would pass: logo and seller top left, title / number / date / amount due top right, service rows with prices, totals right, parties (To / From) and a note at the bottom; no set-1 template puts the parties at the bottom. (d) as #12. |
| 15 | barbosa89 `invoice.bs3.html` | (d) not met as published | (a) yes. (b) would pass: grey sidebar on the left (number, dates, terms, payment methods, QR code), main column with From / To, text, item table, totals and signature; no set-1 template has a sidebar. (d) Bootstrap 3.3.7 from maxcdn, not in the repository (the two images are local). |
| 16 | barbosa89 `invoice.bs4.html`, `invoice.bs5.html` | reject | (b) the same design as #15 on Bootstrap 4 and 5 (and (d): Bootstrap from a CDN). `index.html` is a demo page built at run time by the Tailwind browser script from unpkg: (d). |
| 17 | Invoicebus `src/template/template.html` | reject | (d) its styling exists only as SCSS (`template.scss`, `mobile.scss`, six theme partials); `template.html` links `template.css`, which a Grunt build makes and which is not in the repository. The six themes are colour variants of one layout (b). |
| 18 | FlowPayroll `templates/invoice-template.html` | accept | (a) yes. (b) title with seller name left and number / issue / due dates right over a coloured rule, provider and customer columns, 4-column table (description, quantity, unit price, amount), totals table right, payment-details box, terms line, footer. Closest in set 1 is `tahirtaous` (also header, parties, table, totals, payment box), but that one has boxed party panels with headings, a bordered table and two boxes side by side; a close call, logged as such. (d) a single HTML file with inline CSS. The Markdown files are not HTML layouts. |
| 19 | sahrullahh `index.html` | reject | (b) near copy of `sparksuite`: logo left with "Invoice # / Created / Due" right, seller left and buyer right, 2-column item table (description, amount), totals right. |
| 20 | sahrullahh `invoice-production/invoice.html` | reject | (b) the same file as #19. |
| 21 | vinay20045 `make_invoice.html` | accept | (a) yes. (b) buyer left and seller right in a monospace font, rule, info line with date and number, then one bordered box split in two: the item table (no., description, unit rate, units, cost) on the left and a "label : value" totals column on the right. No set-1 template sets totals beside the items. (d) one HTML file; the values are filled in by its own script from a settings form, which is replaced by Jinja tags; the remote font and the barcode script (CDN) are dropped. |

Result of round 1: **7 accepted** (#1, #6, #8, #9, #10, #18, #21), fewer than the 8 the spec
requires, so the adaptation has not started (spec: stop below 8 only after reporting it).

Open question for the user: #12-#15 fail (d) only because their Bootstrap 3.3.7 stylesheet is
loaded from a CDN. All four use the same file; it is in the official repository
`twbs/bootstrap` (MIT) at tag `v3.3.7` (commit 0b9c4a4007c44201dce9a6cc1a38407005c26c86) as
`dist/css/bootstrap.min.css` (121200 bytes, git blob ed3905e0e0c91d4ed7d8aa14412dffeb038745ff;
`LICENSE` 1085 bytes). With permission to download those two files, the four templates would be
exportable offline with their own stylesheets and would be accepted (11 in all), each carrying a
local copy of the file. Otherwise further sources are needed for the eighth template.

### Selection log (Step 3, round 2: Bootstrap 3.3.7 available)

With the user's approval, two files were downloaded from the official repository
`twbs/bootstrap` at tag `v3.3.7` (commit 0b9c4a4007c44201dce9a6cc1a38407005c26c86) into
`.cache/external2_downloads/twbs__bootstrap-v3.3.7/`: `dist/css/bootstrap.min.css` (121200 bytes,
git blob ed3905e0e0c91d4ed7d8aa14412dffeb038745ff, verified) and `LICENSE` (1085 bytes, MIT).
The rule was applied again to the four candidates that had failed only (d):

| # | Candidate | Decision | Reason |
|---|---|---|---|
| 12 | nirajrajgor `invoice1/` | accept | (d) now met: its own stylesheet plus a local copy of Bootstrap 3.3.7. (b) as logged above; not like any accepted one either (2-column lower part with the invoice number beside the item table). |
| 13 | nirajrajgor `invoice2/` | accept | (d) as #12. (b) compared with #12 (same author, same style): the blocks differ (full-width 4-column task table instead of a number column beside a 3-column table; subtotal + tax band with a dark total box instead of total rows), so not a near copy. |
| 14 | nirajrajgor `invoice3/` | accept | (d) as #12. (b) parties at the bottom, service rows instead of a table: unlike #12, #13 and set 1. |
| 15 | barbosa89 `invoice.bs3.html` | accept | (d) as #12 (its two images are local; both are sample content and are not used). (b) the sidebar layout is unlike every accepted template and set 1. |

Result: **11 accepted** (#1, #6, #8, #9, #10, #12, #13, #14, #15, #18, #21), within 8-12, so
the selection stopped there (no candidate was left after #21).

## Accepted templates

| Layout | Template id | Source (log #) | Kind | Number / date style |
|---|---|---|---|---|
| L21 | `kimai-din5008` | kimai `din5008-invoice` (#1) | HTML (Twig rewritten) | space_comma / dotted |
| L22 | `kimai-docx-company` | kimai `docx-company/company-en.docx` (#6) | DOCX | dot_comma / spaced |
| L23 | `kimai-docx-project` | kimai `docx-project/project-en.docx` (#8) | DOCX | plain_comma / long |
| L24 | `kimai-xlsx-letter` | kimai `xlsx-letter-de/xlsx-letter.xlsx` (#9) | XLSX | plain_dot / iso |
| L25 | `kimai-xlsx-simple` | kimai `xlsx-simple/spreadsheet.xlsx` (#10) | XLSX | space_comma / dotted |
| L26 | `nirajrajgor-1` | nirajrajgor `invoice1` (#12) | HTML + Bootstrap 3.3.7 | dot_comma / spaced |
| L27 | `nirajrajgor-2` | nirajrajgor `invoice2` (#13) | HTML + Bootstrap 3.3.7 | plain_comma / long |
| L28 | `nirajrajgor-3` | nirajrajgor `invoice3` (#14) | HTML + Bootstrap 3.3.7 | plain_dot / iso |
| L29 | `barbosa89` | barbosa89 `invoice.bs3.html` (#15) | HTML + Bootstrap 3.3.7 | space_comma / dotted |
| L30 | `flowpayroll` | FlowPayroll `invoice-template.html` (#18) | HTML | dot_comma / spaced |
| L31 | `vinay20045` | vinay20045 `make_invoice.html` (#21) | HTML | plain_comma / long |

All eleven are MIT and committed with their LICENSE (and `LICENSE.bootstrap` where Bootstrap is
used). They are rebuilt from the clones with
`uv run python -I scripts/adapt_external2_templates.py .cache/external2_downloads templates_external2`;
each SOURCE.md says what was changed. Layout ids and styles are in `configs/external2.yaml`
(`first_layout: 21`, 19 cards per layout).
