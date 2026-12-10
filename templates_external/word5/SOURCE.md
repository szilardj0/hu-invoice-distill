# word5

- Origin: Microsoft Word template gallery (Word -> New -> search "számla"), 'Számla (időtlen).dotx', saved unfilled as `original.docx` on 2026-12-10
- License: Microsoft Office template, free to use with Office; its license does not allow redistribution, so original.* and template.* are git-ignored and kept locally only.
- Changes: placeholders replaced by Jinja tags of the shared context, labels translated or relabelled for the fields a Hungarian invoice needs, spare item and shipping rows removed (scripts/adapt_office_templates.py). Layout, fonts and colours are the template's own. Kerning turned off (Word otherwise writes accented letters as letter plus a separate accent, which no PDF text reader recovers) and the title, printed in the bar's own colour in the original, made white.
