"""Automatic filling of the test set: templates, real-tool export, scan + OCR, spot checks."""

import random
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment
from PIL import Image

from hu_invoice.config import HandmadeConfig, LayoutConfig, load_config
from hu_invoice.handmade import pipeline
from hu_invoice.handmade.fill import (
    Style,
    Tools,
    card_context,
    fill_docx,
    fill_html,
    fill_xlsx,
    find_template,
    make_pdf,
)
from hu_invoice.handmade.scan import degrade, has_language, rasterize, scan_params
from hu_invoice.handmade.store import (
    Paths,
    add_check,
    extract_text,
    item_state,
    load_item,
    new_item,
    read_text,
    save_item,
)
from hu_invoice.schema import Invoice

ROOT = Path(__file__).parents[1]
STYLE = Style("space_comma", "dotted")

HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><base href="{{ base_href }}"></head>
<body><h1>{{ title }}</h1><p>Sorszám: {{ invoice_number }}</p>
<p>Kelt: {{ issue_date }}{% if due_date %} · Határidő: {{ due_date }}{% endif %}</p>
<p>Eladó: {{ seller.name }}, {{ seller.address }}, adószám: {{ seller.tax_number }}</p>
{% if seller.bank_account %}<p>Bankszámla: {{ seller.bank_account }}</p>{% endif %}
<p>Vevő: {{ buyer.name }}, {{ buyer.address }}
{% if buyer.tax_number %}, adószám: {{ buyer.tax_number }}{% endif %}
{% if buyer.eu_vat_number %}, közösségi adószám: {{ buyer.eu_vat_number }}{% endif %}</p>
{% if seller.eu_vat_number %}<p>Eladó közösségi adószáma: {{ seller.eu_vat_number }}</p>{% endif %}
{% if delivery_date %}<p>Teljesítés: {{ delivery_date }}</p>{% endif %}
{% if payment %}<p>Fizetés módja: {{ payment }}</p>{% endif %}
<table>{% for item in items %}<tr><td>{{ item.description }}</td><td>{{ item.quantity }}</td>
<td>{{ item.unit or "" }}</td><td>{{ item.unit_price }}</td><td>{{ item.vat_rate }}</td>
<td>{{ item.net }}</td><td>{{ item.vat or "" }}</td><td>{{ item.gross or "" }}</td></tr>{% endfor %}
</table><p>Nettó: {{ total_net }} {{ currency }} ÁFA: {{ total_vat }} Bruttó: {{ total_gross }}</p>
{% for n in notes %}<p>{{ n }}</p>{% endfor %}</body></html>
"""


def _tag_free(html: str) -> str:
    return re.sub(r"<[^>]+>", "\n", html)


def _templates(tmp: Path) -> Path:
    base = tmp / "templates_external"
    (base / "web").mkdir(parents=True)
    (base / "web" / "template.html").write_text(HTML, encoding="utf-8")

    (base / "word").mkdir()
    doc = Document()
    doc.add_paragraph("{{ title }} {{ invoice_number }}")
    doc.add_paragraph("Eladó: {{ seller.name }}")
    doc.add_paragraph("{%p for item in items %}")
    doc.add_paragraph("{{ item.description }}: {{ item.net }}")
    doc.add_paragraph("{%p endfor %}")
    doc.add_paragraph("Fizetendő: {{ total_gross }} {{ currency }}")
    doc.save(base / "word" / "template.docx")

    (base / "excel").mkdir()
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws["A1"] = "{{ title }}"
    ws["B1"] = "{{ invoice_number }}"
    ws["A3"] = "{{ item.description }}"
    ws["B3"] = "{{ item.net }}"
    ws["A4"] = "Összesen"
    ws["B4"] = "{{ total_gross }}"
    ws.merge_cells("C4:D4")
    wb.save(base / "excel" / "template.xlsx")
    return base


def _invoice(data: dict[str, Any]) -> Invoice:
    return Invoice.model_validate(data)


# ---------------------------------------------------------------- context and fillers


def test_context_formats_values_and_hides_missing(invoice_data: dict[str, Any]) -> None:
    invoice_data["due_date"] = None
    invoice_data["line_items"][0]["unit"] = None
    ctx = card_context("hm-001", _invoice(invoice_data), ["Alanyi adómentes."], STYLE)
    assert ctx["invoice_number"] == "SZ-2026/00042"
    assert ctx["issue_date"] == "2026.03.02."
    assert ctx["due_date"] is None and ctx["items"][0]["unit"] is None
    assert ctx["total_gross"] == "90" + chr(0xA0) + "600"  # no line break inside a number
    assert ctx["seller"]["address_lines"] == ["1052 Budapest,", "Váci utca 12. 3/4."]
    assert ctx["notes"] == ["Alanyi adómentes."]
    assert ctx == card_context("hm-001", _invoice(invoice_data), ["Alanyi adómentes."], STYLE)


def test_find_template(tmp_path: Path) -> None:
    base = _templates(tmp_path)
    assert find_template(base, "excel") == ("xlsx", base / "excel" / "template.xlsx")
    (base / "excel" / "template.html").write_text("x", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        find_template(base, "excel")
    with pytest.raises(FileNotFoundError):
        find_template(base, "missing")


def test_fill_html_escapes_and_sets_base(tmp_path: Path, invoice_data: dict[str, Any]) -> None:
    base = _templates(tmp_path)
    invoice_data["buyer"]["name"] = "Kovács & Fia <Bt.>"
    ctx = card_context("hm-001", _invoice(invoice_data), [], STYLE)
    out = fill_html(base / "web" / "template.html", ctx, tmp_path / "x.html")
    html = out.read_text(encoding="utf-8")
    assert "Kovács &amp; Fia &lt;Bt.&gt;" in html
    assert (base / "web").resolve().as_uri() + "/" in html


def test_fill_docx(tmp_path: Path, invoice_data: dict[str, Any]) -> None:
    base = _templates(tmp_path)
    invoice_data["line_items"].append({**invoice_data["line_items"][0], "description": "Második"})
    ctx = card_context("hm-001", _invoice(invoice_data), [], STYLE)
    out = fill_docx(base / "word" / "template.docx", ctx, tmp_path / "x.docx")
    text = "\n".join(p.text for p in Document(str(out)).paragraphs)
    assert "SZ-2026/00042" in text and "Második: 30" + chr(0xA0) + "000" in text
    assert "{{" not in text and "{%" not in text


@pytest.mark.parametrize("n_items", [0, 1, 3])
def test_fill_xlsx_repeats_item_row(
    tmp_path: Path, invoice_data: dict[str, Any], n_items: int
) -> None:
    base = _templates(tmp_path)
    ctx = card_context("hm-001", _invoice(invoice_data), [], STYLE)
    ctx["items"] = [{**ctx["items"][0], "description": f"Tétel {i}"} for i in range(n_items)]
    out = fill_xlsx(base / "excel" / "template.xlsx", ctx, tmp_path / "x.xlsx")
    ws = load_workbook(out).active
    assert ws is not None
    values = [[c.value for c in row] for row in ws.iter_rows()]
    assert values[0][:2] == [ctx["title"], "SZ-2026/00042"]
    assert [r[0] for r in values[2 : 2 + n_items]] == [f"Tétel {i}" for i in range(n_items)]
    totals_row = 2 + max(n_items, 1) if n_items else 2
    assert values[totals_row][:2] == ["Összesen", "90" + chr(0xA0) + "600"]
    if n_items > 1:
        assert [str(r) for r in ws.merged_cells.ranges] == [f"C{totals_row + 1}:D{totals_row + 1}"]


def test_fill_xlsx_keeps_row_heights_and_line_breaks(
    tmp_path: Path, invoice_data: dict[str, Any]
) -> None:
    base = _templates(tmp_path)
    wb = load_workbook(base / "excel" / "template.xlsx")
    ws = wb.active
    assert ws is not None
    ws.row_dimensions[3].height = 20
    ws.row_dimensions[4].height = 40  # the totals row below the item row
    ws["A5"] = (
        "{{ seller.name }}{% if seller.tax_number %}\nAdószám: {{ seller.tax_number }}{% endif %}"
    )
    ws["A5"].alignment = Alignment(wrap_text=True)
    wb.save(base / "excel" / "template.xlsx")
    ctx = card_context("hm-001", _invoice(invoice_data), [], STYLE)
    ctx["items"] = [ctx["items"][0]] * 3
    out = load_workbook(fill_xlsx(base / "excel" / "template.xlsx", ctx, tmp_path / "x.xlsx"))
    ws = out.active
    assert ws is not None
    assert [ws.row_dimensions[r].height for r in (3, 4, 5, 6)] == [20, 20, 20, 40]
    # A line break right after a block tag is printed, and the row grows to show both lines.
    assert ws["A7"].value == f"{ctx['seller']['name']}\nAdószám: {ctx['seller']['tax_number']}"
    assert (ws.row_dimensions[7].height or 0) >= 2 * 11


def test_fill_xlsx_keeps_grouped_column_widths(
    tmp_path: Path, invoice_data: dict[str, Any]
) -> None:
    base = _templates(tmp_path)
    wb = load_workbook(base / "excel" / "template.xlsx")
    ws = wb.active
    assert ws is not None
    ws.column_dimensions.group("B", "C", hidden=False)  # one <col> entry for B:C
    ws.column_dimensions["B"].width = 30
    ws["C5"] = "{{ seller.name }}\n{{ buyer.name }}"
    ws["C5"].alignment = Alignment(wrap_text=True)
    wb.save(base / "excel" / "template.xlsx")
    ctx = card_context("hm-001", _invoice(invoice_data), [], STYLE)
    out = load_workbook(fill_xlsx(base / "excel" / "template.xlsx", ctx, tmp_path / "x.xlsx"))
    ws = out.active
    assert ws is not None
    dims = {k: (d.min, d.max, d.width) for k, d in ws.column_dimensions.items()}
    assert dims == {"B": (2, 3, 30)}


class _FakeExport:
    """Writes the filled document's text where the PDF should go (tests read it back as text)."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, kind: str, source: Path, pdf: Path) -> None:
        self.calls.append(kind)
        if kind == "html":
            pdf.write_text(_tag_free(source.read_text(encoding="utf-8")), encoding="utf-8")
        else:
            pdf.write_text(f"{kind} export", encoding="utf-8")


def test_make_pdf_keeps_filled_source(tmp_path: Path, invoice_data: dict[str, Any]) -> None:
    base = _templates(tmp_path)
    ctx = card_context("hm-001", _invoice(invoice_data), [], STYLE)
    export = _FakeExport()
    pdf = tmp_path / "out" / "hm-001.pdf"
    make_pdf("html", base / "web" / "template.html", ctx, tmp_path / "work", pdf, export)
    assert "SZ-2026/00042" in pdf.read_text(encoding="utf-8")
    assert (tmp_path / "work" / "hm-001.html").exists()
    assert not pdf.with_suffix(".tmp.pdf").exists()


# ---------------------------------------------------------------- pipeline


@pytest.fixture
def setup(tmp_path: Path, invoice_data: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Any:
    base = _templates(tmp_path)
    cfg = load_config(ROOT / "configs/handmade.yaml", HandmadeConfig).model_copy(
        update={
            "templates_dir": base,
            "layouts": {
                "L01": LayoutConfig(
                    template="web", number_style="space_comma", date_style="dotted"
                ),
                "L02": LayoutConfig(template="excel", number_style="dot_comma", date_style="long"),
            },
            "scan_rate": 0.0,
        }
    )
    paths = Paths(tmp_path / "hm")
    for i, layout in enumerate(["L01", "L01", "L02", "L03"], 1):
        item = new_item(f"hm-{i:03d}", "card", layout)
        item["invoice"] = invoice_data
        save_item(paths, item)
    save_item(paths, new_item("own-001", "own"))
    # The fake export writes text, not a PDF: read it back as text.
    monkeypatch.setattr(
        pipeline, "extract_text", lambda p, layout=True: p.read_text(encoding="utf-8")
    )
    return paths, cfg


def test_fill_items_exports_checks_and_reuses(setup: Any) -> None:
    paths, cfg = setup
    export = _FakeExport()
    report = pipeline.fill_items(paths, cfg, export, ocr=None)
    assert export.calls == ["html", "html", "xlsx"]
    assert report["exported"] == 3 and report["no_template"] == 2  # L03 and the own item
    item = load_item(paths, "hm-001")
    assert item["auto"]["template"] == "web" and item["auto"]["scan"] is False
    assert item_state(paths, item).done  # every value is in the text: accepted unreviewed
    assert not item_state(paths, load_item(paths, "hm-003")).done  # "xlsx export" lacks values

    again = _FakeExport()
    pipeline.fill_items(paths, cfg, again, ocr=None)
    assert again.calls == []  # PDFs exist and templates are unchanged
    pipeline.fill_items(paths, cfg, again, ocr=None, only={"hm-002"}, force=True)
    assert again.calls == ["html"]


def test_fill_items_skips_excluded(setup: Any) -> None:
    paths, cfg = setup
    item = load_item(paths, "hm-001")
    item["excluded"] = True
    save_item(paths, item)
    report = pipeline.fill_items(paths, cfg, _FakeExport(), ocr=None, only={"hm-001"})
    assert report == {"excluded": 1}
    assert item_state(paths, load_item(paths, "hm-001")).status == "excluded"


def test_scanned_items_use_ocr_text_but_check_clean_text(setup: Any) -> None:
    paths, cfg = setup
    cfg = cfg.model_copy(update={"scan_rate": 1.0})
    report = pipeline.fill_items(paths, cfg, _FakeExport(), ocr=None, only={"hm-001"})
    assert report["ocr_pending"] == 1
    assert read_text(paths, "hm-001") is None
    assert item_state(paths, load_item(paths, "hm-001")).status == "no_text"

    def fake_ocr(pdf: Path, rng: random.Random) -> tuple[str, dict[str, Any]]:
        return "SZ-2O26/OOO42 olvashatatlan\n", {"dpi": 200}

    report = pipeline.fill_items(paths, cfg, _FakeExport(), ocr=fake_ocr, only={"hm-001"})
    assert report["ocr"] == 1
    assert read_text(paths, "hm-001") == "SZ-2O26/OOO42 olvashatatlan\n"
    item = load_item(paths, "hm-001")
    assert item["auto"]["scan_params"] == {"dpi": 200}
    assert item_state(paths, item).done  # the clean PDF text had every value
    report = pipeline.fill_items(paths, cfg, _FakeExport(), ocr=fake_ocr, only={"hm-001"})
    assert report["ocr"] == 0  # OCR text exists: not redone


def test_is_scanned_is_seeded(setup: Any) -> None:
    _, cfg = setup
    cfg = cfg.model_copy(update={"scan_rate": 0.3})
    ids = [f"hm-{i:03d}" for i in range(1, 201)]
    picks = [pipeline.is_scanned(cfg, i) for i in ids]
    assert picks == [pipeline.is_scanned(cfg, i) for i in ids]
    assert 40 <= sum(picks) <= 80


def test_spot_checks_sample_and_build(setup: Any) -> None:
    paths, cfg = setup
    pipeline.fill_items(paths, cfg, _FakeExport(), ocr=None)
    chosen = pipeline.sample_spot_checks(paths, 1, seed=1)
    assert len(chosen) == 1 and chosen[0] in ("hm-001", "hm-002")
    assert pipeline.sample_spot_checks(paths, 1, seed=99) == chosen  # picks stay picked

    spot = load_item(paths, chosen[0])
    state = item_state(paths, spot)
    assert (state.required, state.done) == (1, False)

    rows, manifest = pipeline.build_rows(paths, {})
    assert [r["id"] for r in rows] == sorted({"hm-001", "hm-002"} - set(chosen))
    assert rows[0]["tool"] == "html" and rows[0]["template"] == "web"
    assert manifest["auto_keep_rate"] == 0.3333
    assert manifest["spot_check"] == {"sampled": 1}

    # The reviewer looks at it and confirms it unchanged.
    add_check(spot, read_text(paths, spot["id"]), date(2026, 12, 10))
    save_item(paths, spot)
    rows, manifest = pipeline.build_rows(paths, {})
    assert len(rows) == 2
    assert manifest["spot_check"] == {"label_changed": 0, "reviewed": 1, "sampled": 1}
    assert manifest["by_state"] == {"done": 2, "no_text": 2, "problems": 1}


def test_extract_all_leaves_auto_items_alone(setup: Any) -> None:
    from hu_invoice.handmade.store import extract_all

    paths, cfg = setup
    pipeline.fill_items(paths, cfg, _FakeExport(), ocr=None, only={"hm-001"})
    before = read_text(paths, "hm-001")
    report = extract_all(paths)
    assert report["auto"] == ["hm-001"]
    assert read_text(paths, "hm-001") == before


def test_training_renderers_never_read_external_templates() -> None:
    sources = (ROOT / "src/hu_invoice/generator").rglob("*.py")
    for path in sources:
        text = path.read_text(encoding="utf-8")
        assert "templates_external" not in text and "handmade" not in text, path
        assert "external2" not in text, path


# ---------------------------------------------------------------- scan simulation


def _page() -> Image.Image:
    img = Image.new("L", (300, 200), 255)
    img.paste(0, (40, 40, 260, 60))
    return img


def test_scan_degradation_is_seeded() -> None:
    params = scan_params(random.Random(1))
    assert params == scan_params(random.Random(1))
    a, b = degrade(_page(), params, 7), degrade(_page(), params, 7)
    assert a.tobytes() == b.tobytes()
    assert degrade(_page(), params, 8).tobytes() != a.tobytes()
    assert a.size != (300, 200) or params.angle == 0  # rotation expands the canvas


# ---------------------------------------------------------------- real tools (local only)

EDGE = load_config(ROOT / "configs/handmade.yaml", HandmadeConfig).edge_path
_CFG = load_config(ROOT / "configs/handmade.yaml", HandmadeConfig)
TESSERACT = _CFG.tesseract_path
TESSDATA = ROOT / _CFG.tessdata_dir if _CFG.tessdata_dir else None
needs_windows_tools = pytest.mark.skipif(
    sys.platform != "win32" or not EDGE.exists(), reason="needs Edge and Office on Windows"
)


@needs_windows_tools
@pytest.mark.parametrize("template", ["web", "word", "excel"])
def test_real_export_roundtrip(tmp_path: Path, invoice_data: dict[str, Any], template: str) -> None:
    base = _templates(tmp_path)
    kind, path = find_template(base, template)
    ctx = card_context("hm-001", _invoice(invoice_data), [], STYLE)
    pdf = tmp_path / "hm-001.pdf"
    t = Tools(EDGE)
    try:
        make_pdf(kind, path, ctx, tmp_path / "work", pdf, t)
    finally:
        t.close()
    text = extract_text(pdf)
    assert "SZ-2026/00042" in text and "90 600" in text.replace(chr(0xA0), " ")
    if kind != "xlsx":
        assert "Példa Szoftver" in text and "Eladó" in text  # accents survive the round trip
    pages = rasterize(pdf, 100)
    assert pages and pages[0].mode == "L"


def test_has_language_without_tesseract(tmp_path: Path) -> None:
    assert not has_language(tmp_path / "tesseract.exe", "hun")


@pytest.mark.skipif(
    not has_language(TESSERACT, "hun", TESSDATA), reason="Tesseract with hun not installed"
)
def test_real_ocr(tmp_path: Path) -> None:
    from hu_invoice.handmade.scan import ocr

    img = Image.new("L", (900, 120), 255)
    from PIL import ImageDraw, ImageFont

    ImageDraw.Draw(img).text((20, 30), "SZAMLA 2026/00042", fill=0, font=ImageFont.load_default(48))
    assert "2026" in ocr(img, TESSERACT, tessdata_dir=TESSDATA)


def test_generator_can_use_scan_core() -> None:
    from hu_invoice.scan import degrade as core_degrade
    from hu_invoice.scan import scan_params as core_scan_params

    assert core_degrade is degrade
    assert core_scan_params is scan_params
    assert "handmade" not in Path("src/hu_invoice/scan.py").read_text(encoding="utf-8")


def test_clean_ocr_text() -> None:
    from hu_invoice.scan import clean_ocr_text

    assert clean_ocr_text("a  \fb\n\n") == "a\nb\n"
