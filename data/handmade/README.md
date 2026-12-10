# Hand-made test set

The primary test set (SPEC §5.3): invoices typed into **real tools** from data cards, exported,
and reviewed twice. Everything here is synthetic. Generated with `make handmade-cards`
(`configs/handmade.yaml`); card records use indices ≥ 1,000,000, which `gen-records` never
reaches, so no card invoice can be in train/val.

## Workflow

1. **Print / open `cards.html`.** Each card (`hm-001` … `hm-200`) lists one invoice and its
   layout id (`L01` … `L20`, 10 cards each). Values marked *"nincs, ne írd rá"* must not appear
   on the invoice. Notes under *Megjegyzés* must be copied word for word.
2. **One tool per layout.** Pick a different template or tool for each layout id (Word,
   LibreOffice, Excel, Google Docs/Sheets, a no-signup online invoice generator, an e-mail body)
   and note it in `layouts.csv`. Do **not** use a real Hungarian invoicing service in live
   mode: they report every issued invoice to NAV.
3. **Type the card in and export** to `exports/<card id>.pdf` (or `.txt` for an e-mail). When
   printing to PDF from a browser, turn off headers and footers.
4. **Own invoices (optional):** make up an invoice yourself, export it as `exports/own-001.pdf`,
   `own-002.pdf`, …; you label it in step 6.
5. **`make handmade-extract`** extracts the text of every export into `texts/`.
6. **`make handmade-review`** opens a local page (http://127.0.0.1:8765). For each invoice it
   shows the text, the label form, and the checker's findings:
   - *Hiba* (red): a label value is not in the text, or the label is invalid: fix the label
     (if the tool changed a value, e.g. rounding) or the export.
   - *Nézd meg* (orange): text the label does not contain, or arithmetic that does not add up:
     look, then accept or fix.
   - Press **Ellenőriztem ✓** after reviewing. Each invoice needs two reviews, ideally on
     different days; editing the label or re-exporting resets them.
7. **`make handmade-build`** writes `test_handmade.jsonl` from every invoice reviewed twice.

## Files

| Path | What |
|---|---|
| `cards.html` | printable data cards |
| `layouts.csv` | layout id → tool used |
| `exports/` | your PDF/TXT exports |
| `texts/` | extracted text (model input) |
| `items/<id>.json` | label, review steps, comment |
| `test_handmade.jsonl` | the finished test set |
