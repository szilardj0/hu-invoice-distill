"""Fill data cards into third-party templates and export them to PDF with real tools.

A template lives in templates_external/<template_id>/ as exactly one of template.html,
template.docx or template.xlsx (an external template with its labels translated and its sample
values replaced by Jinja tags), plus SOURCE.md naming origin and license. The training
renderers never read this directory (tests/test_handmade_fill.py checks it).

Every template sees the same context (see `card_context`): values already formatted in the
layout's number and date style, so the template decides only where and how they appear.

Exports: HTML through headless Edge, DOCX through Word, XLSX through Excel (both by COM
automation on Windows). PDF text extraction then yields the test input, as for a real document.
"""

import copy
import math
import random
import shutil
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import jinja2
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.worksheet.worksheet import Worksheet

from hu_invoice.generator.formatting import format_amount, format_date, format_quantity
from hu_invoice.generator.render import CURRENCY_TEXT, PAYMENT_TEXT, TITLES
from hu_invoice.schema import Invoice, Party

TEMPLATE_KINDS = ("html", "docx", "xlsx")
NBSP = chr(0xA0)


@dataclass(frozen=True)
class Style:
    number_style: str
    date_style: str


def _address_lines(address: str | None) -> list[str]:
    """'1052 Budapest, Váci utca 12.' -> ['1052 Budapest,', 'Váci utca 12.'] (the comma kept)."""
    if not address:
        return []
    head, sep, tail = address.partition(", ")
    return [head + ",", tail] if sep else [address]


def _nbsp(value: str) -> str:
    """Numbers and dates keep together in narrow table cells, as invoicing software prints them
    ("2 132 000" must not wrap after "2 132")."""
    return value.replace(" ", NBSP)


def _party(p: Party) -> dict[str, Any]:
    return {
        "name": p.name,
        "address": p.address,
        "address_lines": _address_lines(p.address),
        "tax_number": p.tax_number,
        "eu_vat_number": p.eu_vat_number,
        "bank_account": p.bank_account,
    }


def card_context(item_id: str, inv: Invoice, notes: list[str], style: Style) -> dict[str, Any]:
    """Everything a template may show, as display strings. None means: leave it off."""
    rng = random.Random(f"{item_id}:fill")
    decimals = 0 if inv.currency == "HUF" else 2

    def money(v: Decimal | None) -> str | None:
        return None if v is None else _nbsp(format_amount(v, style.number_style, decimals))

    def day(key: str) -> str | None:
        d = getattr(inv, key)
        return None if d is None else _nbsp(format_date(d, style.date_style))

    def rate(code: str) -> str:
        return f"{code}%" if code.isdigit() else code

    items = [
        {
            "no": i,
            "description": li.description,
            "quantity": _nbsp(format_quantity(li.quantity, style.number_style)),
            "unit": li.unit,
            "unit_price": money(li.unit_price_net),
            "vat_rate": rate(li.vat_rate),
            "net": money(li.net_amount),
            "vat": money(li.vat_amount),
            "gross": money(li.gross_amount),
        }
        for i, li in enumerate(inv.line_items, 1)
    ]
    return {
        "title": rng.choice(TITLES[inv.invoice_type]),
        "invoice_number": inv.invoice_number,
        "issue_date": day("issue_date"),
        "delivery_date": day("delivery_date"),
        "due_date": day("due_date"),
        "payment": rng.choice(PAYMENT_TEXT[inv.payment_method]) if inv.payment_method else None,
        "currency": CURRENCY_TEXT[inv.currency][0],
        "seller": _party(inv.seller),
        "buyer": _party(inv.buyer),
        "items": items,
        "total_net": money(inv.total_net),
        "total_vat": money(inv.total_vat),
        "total_gross": money(inv.total_gross),
        "notes": notes,
    }


def find_template(templates_dir: Path, template_id: str) -> tuple[str, Path]:
    found = [
        (kind, templates_dir / template_id / f"template.{kind}")
        for kind in TEMPLATE_KINDS
        if (templates_dir / template_id / f"template.{kind}").exists()
    ]
    if len(found) != 1:
        raise FileNotFoundError(
            f"{templates_dir / template_id}: expected one template.(html|docx|xlsx)"
        )
    return found[0]


# ---------------------------------------------------------------- filling


def _jinja(
    searchpath: Path | None = None, autoescape: bool = False, trim: bool = True
) -> jinja2.Environment:
    """trim=False for spreadsheet cells, where a line break right after a block tag
    ("{% if x %}\\nAdószám: ...") is meant to be printed."""
    loader = jinja2.FileSystemLoader(searchpath) if searchpath else None
    return jinja2.Environment(
        loader=loader,
        autoescape=autoescape,
        undefined=jinja2.StrictUndefined,
        trim_blocks=trim,
        lstrip_blocks=trim,
        keep_trailing_newline=True,
    )


def fill_html(template: Path, ctx: dict[str, Any], out: Path) -> Path:
    ctx = {**ctx, "base_href": template.parent.resolve().as_uri() + "/"}
    html = _jinja(template.parent, autoescape=True).get_template(template.name).render(ctx)
    out.write_text(html, encoding="utf-8", newline="\n")
    return out


def fill_docx(template: Path, ctx: dict[str, Any], out: Path) -> Path:
    from docxtpl import DocxTemplate  # type: ignore[import-untyped]  # only for Word templates

    doc = DocxTemplate(str(template))
    doc.render(ctx, jinja_env=_jinja(autoescape=True))
    doc.save(str(out))
    return out


def _render_cell(env: jinja2.Environment, value: Any, ctx: dict[str, Any]) -> Any:
    if isinstance(value, str) and ("{{" in value or "{%" in value):
        return env.from_string(value).render(ctx)
    return value


def _item_row(ws: Worksheet) -> int | None:
    for row in ws.iter_rows():
        if any(isinstance(c.value, str) and "item." in c.value for c in row):
            return int(row[0].row or 0)
    return None


def fill_xlsx(template: Path, ctx: dict[str, Any], out: Path) -> Path:
    """Cells hold Jinja expressions; the one row that mentions `item.` repeats per line item."""
    env = _jinja(trim=False)
    wb = load_workbook(template)
    for ws in wb.worksheets:
        row = _item_row(ws)
        if row is not None:
            items = ctx["items"]
            # (column, template text, style) of the item row, read before anything is written.
            source: list[tuple[int, Any, Any]] = [
                (col, cell.value, copy.copy(getattr(cell, "_style", None)))
                for col in range(1, ws.max_column + 1)
                for cell in [ws.cell(row, col)]
            ]
            height = ws.row_dimensions[row].height
            if len(items) > 1:
                ws.insert_rows(row + 1, len(items) - 1)
                _shift_merged(ws, row, len(items) - 1)
                _shift_row_heights(ws, row, len(items) - 1)
            for i, item in enumerate(items):
                for col, value, style in source:
                    target: Any = ws.cell(row + i, col)
                    if isinstance(target, MergedCell):
                        continue
                    if style is not None:
                        target._style = copy.copy(style)
                    target.value = _render_cell(env, value, {**ctx, "item": item})
                ws.row_dimensions[row + i].height = height
            if not items:
                ws.delete_rows(row)
        for cells in ws.iter_rows():
            for cell in cells:
                if isinstance(cell, MergedCell):
                    continue
                any_cell: Any = cell
                any_cell.value = _render_cell(env, any_cell.value, ctx)
        _fit_row_heights(ws)
    wb.save(out)
    return out


def _cell_width(ws: Worksheet, cell: Any) -> float:
    """Width in Excel's character units, over the whole merged range the cell starts."""
    cols = [cell.column]
    for rng in ws.merged_cells.ranges:
        if rng.min_row == cell.row and rng.min_col == cell.column:
            cols = list(range(rng.min_col, rng.max_col + 1))
    return sum(_column_width(ws, c) for c in cols)


def _column_width(ws: Worksheet, col: int) -> float:
    """Read-only: indexing ws.column_dimensions would add an entry, and a saved default-width
    entry splits a column group ("D:E" sharing one width) apart."""
    for dim in ws.column_dimensions.values():
        if dim.min is not None and dim.max is not None and dim.min <= col <= dim.max:
            return float(dim.width) if dim.width else 8.43
    return 8.43


def _fit_row_heights(ws: Worksheet) -> None:
    """Excel keeps a row's stored height when it opens a file: give rows whose wrapped cells
    now need more lines (line breaks, or text longer than the cell is wide) the room for them
    (never shrinking a row). An estimate: column widths count characters of an 11-point font."""
    for cells in ws.iter_rows():
        need = 0.0
        for c in cells:
            if isinstance(c, MergedCell) or not isinstance(c.value, str) or not c.value:
                continue
            if c.alignment is None or not c.alignment.wrap_text:
                continue
            size = float(c.font.sz or 11) if c.font is not None and c.font.sz else 11.0
            per_line = max(1.0, _cell_width(ws, c) * 11 / size * 1.1)
            lines = sum(max(1, math.ceil(len(part) / per_line)) for part in c.value.split("\n"))
            if lines > 1:
                need = max(need, lines * size * 1.55 + 4)
        if need:
            dim = ws.row_dimensions[int(cells[0].row or 0)]
            if dim.height is None or dim.height < need:
                dim.height = round(need, 1)


def _shift_row_heights(ws: Worksheet, row: int, extra: int) -> None:
    """insert_rows does not move row heights either: rows below the item row keep theirs."""
    for r in range(max([ws.max_row, *ws.row_dimensions.keys()]), row, -1):
        if r - extra > row:
            ws.row_dimensions[r].height = ws.row_dimensions[r - extra].height


def _shift_merged(ws: Worksheet, row: int, extra: int) -> None:
    """openpyxl's insert_rows leaves merged ranges in place; move those below the item row."""
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row > row:
            ws.merged_cells.remove(rng)
            rng.shift(0, extra)
            ws.merged_cells.add(rng)


# ---------------------------------------------------------------- exporting


class Exporter(Protocol):
    def __call__(self, kind: str, source: Path, pdf: Path) -> None: ...


@dataclass
class Tools:
    """Real tools turning filled documents into PDFs. Office apps start once per batch."""

    edge: Path
    wait_s: float = 60.0
    _word: Any = None
    _excel: Any = None

    def __call__(self, kind: str, source: Path, pdf: Path) -> None:
        src, dst = str(source.resolve()), str(pdf.resolve())
        if kind == "html":
            subprocess.run(
                [
                    str(self.edge),
                    "--headless",
                    "--disable-gpu",
                    "--no-pdf-header-footer",
                    f"--print-to-pdf={dst}",
                    source.resolve().as_uri(),
                ],
                check=True,
                capture_output=True,
                timeout=120,
            )
        elif kind == "docx":
            doc = self._office("Word.Application", "_word").Documents.Open(src, ReadOnly=True)
            try:
                doc.SaveAs2(dst, FileFormat=17)  # wdFormatPDF
            finally:
                doc.Close(False)
        elif kind == "xlsx":
            book = self._office("Excel.Application", "_excel").Workbooks.Open(src, ReadOnly=True)
            try:
                book.ExportAsFixedFormat(0, dst)  # xlTypePDF
            finally:
                book.Close(False)
        else:
            raise ValueError(kind)
        if not _wait_for_file(pdf, self.wait_s):
            raise RuntimeError(f"{kind} export produced no PDF: {pdf}")

    def _office(self, prog_id: str, attr: str) -> Any:
        if getattr(self, attr) is None:
            import win32com.client  # Windows only

            app = win32com.client.DispatchEx(prog_id)  # type: ignore[no-untyped-call]
            app.Visible = False
            app.DisplayAlerts = False
            setattr(self, attr, app)
        return getattr(self, attr)

    def close(self) -> None:
        for attr in ("_word", "_excel"):
            app = getattr(self, attr)
            if app is not None:
                app.Quit()
                setattr(self, attr, None)


def _wait_for_file(path: Path, timeout_s: float, poll_s: float = 0.2) -> bool:
    """The msedge launcher returns before the browser has written the PDF: wait until the
    file exists and its size stops changing."""
    deadline = time.monotonic() + timeout_s
    last = -1
    while time.monotonic() < deadline:
        size = path.stat().st_size if path.exists() else -1
        if size > 0 and size == last:
            return True
        last = size
        time.sleep(poll_s)
    return False


@contextmanager
def tools(edge: Path) -> Iterator[Tools]:
    t = Tools(edge)
    try:
        yield t
    finally:
        t.close()


FILLERS = {"html": fill_html, "docx": fill_docx, "xlsx": fill_xlsx}


def make_pdf(
    kind: str, template: Path, ctx: dict[str, Any], work: Path, pdf: Path, export: Exporter
) -> None:
    """Fill the template into work/ (kept for debugging) and export it to pdf."""
    work.mkdir(parents=True, exist_ok=True)
    pdf.parent.mkdir(parents=True, exist_ok=True)
    filled = FILLERS[kind](template, ctx, work / f"{pdf.stem}.{kind}")
    tmp = pdf.with_suffix(".tmp.pdf")
    tmp.unlink(missing_ok=True)
    export(kind, filled, tmp)
    shutil.move(tmp, pdf)
