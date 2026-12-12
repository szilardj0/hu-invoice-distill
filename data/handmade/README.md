# External-template test set

The headline test set (SPEC §5.3). Everything here is synthetic. 200 held-out records
(`configs/handmade.yaml`; indices ≥ 1,000,000, which `gen-records` never reaches) are filled
automatically into ~20 **third-party templates** (`templates_external/`) that the training
generator never uses, exported to PDF by real tools (Edge, Word, Excel) and read back by PDF text
extraction. About 30% also go through a simulated scan and real OCR (Tesseract): their input is
the OCR text, while the checker reads the clean PDF text.

Caveat: the layouts are new to the model, but the field contents come from the same generator as
the training data. Fully hand-made `own-NNN` invoices would remove that caveat; the pipeline
supports them, but none were made for v1.

## Pipeline

1. `make handmade-cards`: data cards (`cards.html`) and one item file per card.
2. `make handmade-fill`: fill each card into its layout's template, export, extract, OCR.
   Rerunning reuses existing PDFs; it adds missing OCR texts once Tesseract and its Hungarian
   data are there (`make tessdata` fetches the data into `.cache/tessdata/`).
3. `make handmade-sample`: pick 40 random auto-accepted invoices for the spot check.
4. `make handmade-review`: local review page (http://127.0.0.1:8765):
   - spot-check items: compare label and invoice, fix the label if needed, press
     **Ellenőriztem ✓** (one review); **Kizárom ✕** removes a garbled one;
   - own invoices, optional (`exports/own-001.pdf`, … then `make handmade-extract`): label
     them in the form, review twice on different days.
5. `make handmade-build`: `test_handmade.jsonl` and `MANIFEST.json` (keep rate, spot-check
   outcome: how many labels the reviewer had to change).

An item is in the test set when it is not excluded and:
- auto-filled, not sampled: the checker finds every label value in the PDF text and nothing extra;
- spot-check sample: one review;
- own invoice (or a card typed by hand): two reviews.

## Files

| Path | What |
|---|---|
| `cards.html` | data cards (also usable for typing invoices by hand) |
| `exports/` | PDFs (auto-filled) and hand-made exports |
| `work/` | the filled HTML/DOCX/XLSX before export (debugging) |
| `texts/<id>.txt` | model input; `<id>.source.txt` = clean PDF text of a scanned item |
| `items/<id>.json` | label, fill details, review steps |
| `test_handmade.jsonl` | the finished test set |
