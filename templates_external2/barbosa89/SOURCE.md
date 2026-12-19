# barbosa89

- Origin: https://github.com/barbosa89/invoice-template, commit 0f7e9d66908b2c422821d408837240af81a199a3, `invoice.bs3.html`
- License: MIT (see LICENSE in this directory)
- Changes: Demo notice and scripts removed; the sample QR code and signature images and the
  'Page 1 of 1' line dropped; labels translated, sample values replaced by Jinja
  tags; the sidebar holds number, dates, payment terms (method, currency) and the
  bank account; the note paragraph holds the notes; the discount row is dropped.
  Its stylesheet Bootstrap 3.3.7, loaded from a CDN in the original, is a local copy:
  `bootstrap.min.css` from https://github.com/twbs/bootstrap at tag v3.3.7 (commit
  0b9c4a4007c44201dce9a6cc1a38407005c26c86, `dist/css/bootstrap.min.css`, git blob
  ed3905e0e0c91d4ed7d8aa14412dffeb038745ff, plus a final newline), MIT, license in
  `LICENSE.bootstrap`.
