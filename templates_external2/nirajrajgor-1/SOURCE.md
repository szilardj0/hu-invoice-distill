# nirajrajgor-1

- Origin: https://github.com/nirajrajgor/html-invoice-templates, commit a841e79e53bc46ba7e4ca1d70ffc9d33fa04dce9, `invoice1/invoice1.html + invoice1.css`
- License: MIT (see LICENSE in this directory)
- Changes: Remote font (Montserrat) and scripts removed (the page's own editing tools: edit bar, row
  buttons, logo upload), the sample logo `Acme.png` dropped. Labels translated, sample values replaced by Jinja
  tags; 'Reference' holds delivery and due date, payment method and currency; the
  footer's web / e-mail / phone columns hold seller name, tax number and bank account;
  values the 3-column table has no column for share a cell; 'Terms' holds the notes.
  Its stylesheet Bootstrap 3.3.7, loaded from a CDN in the original, is a local copy:
  `bootstrap.min.css` from https://github.com/twbs/bootstrap at tag v3.3.7 (commit
  0b9c4a4007c44201dce9a6cc1a38407005c26c86, `dist/css/bootstrap.min.css`, git blob
  ed3905e0e0c91d4ed7d8aa14412dffeb038745ff, plus a final newline), MIT, license in
  `LICENSE.bootstrap`.
