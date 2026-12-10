"""Turn Microsoft Office gallery invoice templates into test-set templates.

The originals (Word/Excel -> New -> search "számla", saved unfilled as
templates_external/<id>/original.docx|xlsx) may not be redistributed, so they and the adapted
template.* stay local (git-ignored); this script and each SOURCE.md are committed, so the set
can be rebuilt from the same gallery templates.

Word (python-docx): content controls are unwrapped (logo placeholders dropped), labels are
translated, sample text is replaced by docxtpl tags of the shared context
(templates_external/README.md) and spare item rows are removed. Each changed paragraph keeps the
formatting of a paragraph of the original.

Excel (by COM automation, so that Excel itself shifts rows, merged cells and styles): tables are
converted to ranges, named ranges and the settings sheet are removed, every formula is replaced by
a Jinja value, spare item rows are deleted and the sheet is fitted to one page wide.

Usage: uv run python scripts/adapt_office_templates.py templates_external
"""

import contextlib
import copy
import re
import sys
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from docx import Document
from docx.document import Document as DocxDocument
from docx.table import Table
from lxml import etree

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


# A line of a rewritten block: its text, and which original paragraph (by index in the block)
# lends it its formatting.
Line = str | tuple[str, int]

# ---------------------------------------------------------------- shared Jinja snippets


def party(p: str, ref: int = 0, name_ref: int | None = None) -> list[Line]:
    """Name, address lines and the identifiers the invoice has, one paragraph each."""
    lines: list[Line] = [(f"{{{{ {p}.name }}}}", ref if name_ref is None else name_ref)]
    lines += [
        (f"{{%p for line in {p}.address_lines %}}", ref),
        ("{{ line }}", ref),
        ("{%p endfor %}", ref),
    ]
    for key, label in (
        ("tax_number", "Adószám"),
        ("eu_vat_number", "Közösségi adószám"),
        ("bank_account", "Bankszámla"),
    ):
        lines += [
            (f"{{%p if {p}.{key} %}}", ref),
            (f"{label}: {{{{ {p}.{key} }}}}", ref),
            ("{%p endif %}", ref),
        ]
    return lines


def optional(label: str, key: str, ref: int = 0) -> list[Line]:
    return [(f"{{%p if {key} %}}", ref), (f"{label}: {{{{ {key} }}}}", ref), ("{%p endif %}", ref)]


def payment_block(ref: int = 0) -> list[Line]:
    return [
        *optional("Teljesítés", "delivery_date", ref),
        *optional("Fizetési határidő", "due_date", ref),
        *optional("Fizetési mód", "payment", ref),
        ("Pénznem: {{ currency }}", ref),
    ]


def notes_block(ref: int = 0) -> list[Line]:
    return [("{%p for n in notes %}", ref), ("{{ n }}", ref), ("{%p endfor %}", ref)]


# Four item columns: quantity | description | unit price | line total.
ITEM_CELLS: list[list[Line]] = [
    ["{{ item.quantity }} {{ item.unit or '' }}"],
    [
        "{{ item.description }}",
        "ÁFA {{ item.vat_rate }}{% if item.vat %}: {{ item.vat }}{% endif %}",
    ],
    ["{{ item.unit_price }}"],
    ["{{ item.net }}", "{%p if item.gross %}", "bruttó {{ item.gross }}", "{%p endif %}"],
]
WITH_CURRENCY = "{{ %s }} {{ currency }}"

# ---------------------------------------------------------------- Word primitives


def drop_logo_placeholders(root: Any) -> None:
    for sdt in list(root.iter(w("sdt"))):
        alias = sdt.find(f"{w('sdtPr')}/{w('alias')}")
        name = (alias.get(w("val")) if alias is not None else "") or ""
        if any(s in name.lower() for s in ("logo", "embl")):
            sdt.getparent().remove(sdt)


def unwrap_content_controls(root: Any) -> None:
    """Replace every content control by its content (placeholder text included)."""
    while sdts := list(root.iter(w("sdt"))):
        sdt = sdts[0]
        content = sdt.find(w("sdtContent"))
        parent = sdt.getparent()
        at = parent.index(sdt)
        for i, child in enumerate(list(content) if content is not None else []):
            parent.insert(at + i, child)
        parent.remove(sdt)
    for style in list(root.iter(w("rStyle"))):
        if style.get(w("val")) == "PlaceholderText":
            style.getparent().remove(style)


def make_paragraph(ref: Any, text: str) -> Any:
    """A copy of paragraph `ref` (its paragraph and first-run formatting) holding `text`."""
    p = copy.deepcopy(ref)
    runs = [r for r in p.iter(w("r")) if r.find(w("t")) is not None] or list(p.iter(w("r")))
    rpr = runs[0].find(w("rPr")) if runs else None
    for child in list(p):
        if child.tag != w("pPr"):
            p.remove(child)
    if text:
        run = etree.SubElement(p, w("r"))
        if rpr is not None:
            run.append(copy.deepcopy(rpr))
        t = etree.SubElement(run, w("t"))
        t.text = text
        t.set(XML_SPACE, "preserve")
    return p


def replace_paragraphs(paragraphs: Sequence[Any], lines: Sequence[Line]) -> None:
    """Replace consecutive paragraphs by one paragraph per line (formatted after the original
    paragraph the line names)."""
    refs = [copy.deepcopy(p) for p in paragraphs]
    parent = paragraphs[0].getparent()
    at = parent.index(paragraphs[0])
    for p in paragraphs:
        parent.remove(p)
    for i, line in enumerate(lines):
        text, k = (line, 0) if isinstance(line, str) else line
        parent.insert(at + i, make_paragraph(refs[min(k, len(refs) - 1)], text))


def cell_lines(tc: Any, lines: Sequence[Line]) -> None:
    paragraphs = tc.findall(w("p"))
    if not paragraphs:  # the cell held only a (dropped) logo placeholder
        paragraphs = [etree.SubElement(tc, w("p"))]
    replace_paragraphs(paragraphs, lines or [""])


def cell(table: Table, row: int, col: int) -> Any:
    return table.cell(row, col)._tc


def set_cells(table: Table, values: dict[tuple[int, int], Sequence[Line]]) -> None:
    for (r, c), lines in values.items():
        cell_lines(cell(table, r, c), lines)


def row_cells(table: Table, row: int) -> list[Any]:
    return list(table.rows[row]._tr.findall(w("tc")))


def item_rows(table: Table, first: int, last: int, cells: Sequence[Sequence[Line]]) -> None:
    """Rows first..last are empty item rows: the first three become the docxtpl loop
    (for / item / endfor), the rest are removed."""
    rows = [table.rows[i]._tr for i in range(first, last + 1)]
    for tag, tr in (("{%tr for item in items %}", rows[0]), ("{%tr endfor %}", rows[2])):
        for i, tc in enumerate(tr.findall(w("tc"))):
            cell_lines(tc, [tag if i == 0 else ""])
    for tc, lines in zip(rows[1].findall(w("tc")), cells, strict=True):
        cell_lines(tc, lines)
    for tr in rows[3:]:
        tr.getparent().remove(tr)


def recolor(tc: Any, rgb: str) -> None:
    """Give every run of a cell the font colour `rgb`."""
    for run in tc.iter(w("r")):
        rpr = run.find(w("rPr"))
        if rpr is None:
            rpr = etree.Element(w("rPr"))
            run.insert(0, rpr)
        for old in rpr.findall(w("color")):
            rpr.remove(old)
        etree.SubElement(rpr, w("color")).set(w("val"), rgb)


def delete_row(table: Table, row: int) -> None:
    tr = table.rows[row]._tr
    tr.getparent().remove(tr)


def body_paragraph(doc: DocxDocument, startswith: str) -> Any:
    found = [p._p for p in doc.paragraphs if p.text.startswith(startswith)]
    if len(found) != 1:
        raise ValueError(f"expected one paragraph starting {startswith!r}, found {len(found)}")
    return found[0]


def remove(element: Any) -> None:
    element.getparent().remove(element)


def parts(doc: DocxDocument) -> list[Any]:
    """Body plus the headers and footers the document defines (python-docx would add a
    definition for any other one we touched)."""
    found = [doc.element.body]
    for s in doc.sections:
        for hf in (s.header, s.footer, s.first_page_header, s.first_page_footer):
            if not hf.is_linked_to_previous:
                found.append(hf._element)
    return found


def check_leftovers(doc: DocxDocument, words: Sequence[str]) -> None:
    xml = "".join(etree.tostring(part, encoding="unicode") for part in parts(doc))
    texts = " ".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", xml))
    left = [x for x in words if x in texts]
    if left:
        raise ValueError(f"sample text left in template: {left}")


SAMPLE_WORDS = (
    "Cégnév",
    "Cég neve",
    "jelmondat",
    "Irányítószám",
    "Telefon",
    "Termék",
    "Dátum",
    "[",
    "Page",
)

# ---------------------------------------------------------------- Word templates


def word1(doc: DocxDocument) -> None:
    """'Szolgáltatásszámla (Zöld színátmenetes arculat)'."""
    t0, t1, t2, t3, t4 = doc.tables
    set_cells(
        t0,
        {
            (0, 0): ["{{ title|upper }}"],
            (1, 0): [("KELTE", 0), ("{{ issue_date }}", 1)],
            (1, 1): [("SZÁMLASZÁM", 0), ("{{ invoice_number }}", 1)],
            (1, 2): [("ELADÓ", 0), *party("seller", 1)],
            (2, 0): [("VEVŐ", 0), *party("buyer", 1)],
        },
    )
    set_cells(
        t1,
        {
            (0, 0): ["TELJESÍTÉS"],
            (0, 1): ["FIZETÉSI MÓD"],
            (0, 2): ["PÉNZNEM"],
            (0, 3): ["HATÁRIDŐ"],
            (1, 0): ["{{ delivery_date or '' }}"],
            (1, 1): ["{{ payment or '' }}"],
            (1, 2): ["{{ currency }}"],
            (1, 3): ["{{ due_date or '' }}"],
        },
    )
    set_cells(t2, {(0, 3): ["Nettó összeg"]})
    item_rows(t3, 0, 3, ITEM_CELLS)
    set_cells(
        t4,
        {
            (0, 0): ["Nettó összesen"],
            (0, 1): [WITH_CURRENCY % "total_net"],
            (1, 0): ["ÁFA"],
            (1, 1): [WITH_CURRENCY % "total_vat"],
            (2, 0): ["Fizetendő"],
            (2, 1): [WITH_CURRENCY % "total_gross"],
        },
    )
    after = t4._tbl.getnext()
    note = make_paragraph(after, "")
    after.addprevious(note)
    replace_paragraphs([note], notes_block())


def word2(doc: DocxDocument) -> None:
    """'Számla' (Word gallery)."""
    t0, t1, t2, t3, t4 = doc.tables
    set_cells(
        t0,
        {
            (0, 0): party("seller", 2, name_ref=0),
            (0, 1): [
                ("{{ title|upper }}", 0),
                ("SZÁMLASZÁM: {{ invoice_number }}", 1),
                ("KELTE: {{ issue_date }}", 2),
            ],
            (1, 0): [("Vevő:", 0), *party("buyer", 1)],
            (1, 1): [("Teljesítés és fizetés:", 0), *payment_block(1)],
        },
    )
    set_cells(t1, {(0, 0): [("Megjegyzések:", 0), *notes_block(1)]})
    remove(t2._tbl)
    item_rows(t3, 1, 8, ITEM_CELLS)
    set_cells(
        t4,
        {
            (0, 1): ["NETTÓ ÖSSZESEN"],
            (0, 2): [WITH_CURRENCY % "total_net"],
            (1, 1): ["ÁFA"],
            (1, 2): [WITH_CURRENCY % "total_vat"],
            (3, 1): ["FIZETENDŐ ÖSSZESEN"],
            (3, 2): [WITH_CURRENCY % "total_gross"],
        },
    )
    delete_row(t4, 2)
    remove(body_paragraph(doc, "Minden csekk"))
    remove(body_paragraph(doc, "Ha a számlával"))


def word3(doc: DocxDocument) -> None:
    """'Szolgáltatási számla (egyszerű vonalas arculat)'."""
    t0, t1, t2 = doc.tables
    set_cells(
        t0,
        {
            (0, 2): ["{{ title|upper }}"],
            (1, 0): [""],
            (1, 2): [("Kelte: {{ issue_date }}", 0), ("SZÁMLA SORSZÁMA: {{ invoice_number }}", 1)],
            (2, 1): ["Vevő:"],
            (2, 2): party("buyer"),
        },
    )
    set_cells(
        t1,
        {
            (0, 0): ["Teljesítés"],
            (0, 1): ["Fizetési mód"],
            (0, 2): ["Pénznem"],
            (0, 3): ["Fizetési határidő"],
            (1, 0): ["{{ delivery_date or '' }}"],
            (1, 1): ["{{ payment or '' }}"],
            (1, 2): ["{{ currency }}"],
            (1, 3): ["{{ due_date or '' }}"],
        },
    )
    set_cells(t2, {(0, 3): ["Nettó összeg"]})
    set_cells(
        t2,
        {
            (13, 2): ["Nettó összesen"],
            (13, 3): [WITH_CURRENCY % "total_net"],
            (14, 2): ["ÁFA"],
            (14, 3): [WITH_CURRENCY % "total_vat"],
            (15, 2): ["Összesen"],
            (15, 3): [WITH_CURRENCY % "total_gross"],
        },
    )
    item_rows(t2, 1, 12, ITEM_CELLS)
    replace_paragraphs([body_paragraph(doc, "Minden csekk")], notes_block())
    seller = (
        "{{ seller.name }} | {{ seller.address }}"
        "{% if seller.tax_number %} | Adószám: {{ seller.tax_number }}{% endif %}"
    )
    accounts = (
        "{% if seller.eu_vat_number %}Közösségi adószám: {{ seller.eu_vat_number }}{% endif %}"
        "{% if seller.eu_vat_number and seller.bank_account %} | {% endif %}"
        "{% if seller.bank_account %}Bankszámla: {{ seller.bank_account }}{% endif %}"
    )
    replace_paragraphs([body_paragraph(doc, "Cégnév")], [seller, accounts])


def word5(doc: DocxDocument) -> None:
    """'Számla (időtlen)'."""
    # Its styles turn on kerning, with which Word writes accented letters as base letter plus a
    # separate accent ("Adó sza m"): no PDF text reader then sees the values. Kerning off.
    for kern in list(doc.styles.element.iter(w("kern"))):
        kern.getparent().remove(kern)
    header = doc.sections[0].first_page_header
    set_cells(header.tables[0], {(0, 0): party("seller"), (0, 1): [""]})
    t0, t1, t2, t3 = doc.tables
    set_cells(
        t0,
        {(0, 0): ["{{ title|upper }} {{ invoice_number }}"], (0, 1): ["Kelte: {{ issue_date }}"]},
    )
    # The original prints the title in the bar's own colour (invisible on paper, yet in the
    # PDF text); white like the date beside it.
    recolor(cell(t0, 0, 0), "FFFFFF")
    set_cells(
        t1,
        {
            (0, 0): ["Vevő"],
            (0, 1): ["Teljesítés és fizetés"],
            (0, 2): ["Megjegyzések"],
            (1, 0): party("buyer"),
            (1, 1): payment_block(),
            (1, 2): [*notes_block(), ""],  # a cell must keep a paragraph when notes is empty
        },
    )
    item_rows(t2, 1, 10, ITEM_CELLS)
    set_cells(
        t3,
        {
            (0, 0): ["Nettó összesen"],
            (0, 1): [WITH_CURRENCY % "total_net"],
            (1, 0): ["ÁFA"],
            (1, 1): [WITH_CURRENCY % "total_vat"],
            (3, 0): ["Fizetendő összesen"],
            (3, 1): [WITH_CURRENCY % "total_gross"],
        },
    )
    delete_row(t3, 2)
    for part in parts(doc):
        for t in part.iter(w("t")):
            if t.text == "Page ":
                t.text = "Oldal: "


WORD: dict[str, Callable[[DocxDocument], None]] = {
    "word1": word1,
    "word2": word2,
    "word3": word3,
    "word5": word5,
}


def adapt_docx(src: Path, dst: Path, edit: Callable[[DocxDocument], None]) -> None:
    doc = Document(str(src))
    for part in parts(doc):
        drop_logo_placeholders(part)
        unwrap_content_controls(part)
    edit(doc)
    # Rows of exact height would clip filled cells holding more lines than the sample text.
    for part in parts(doc):
        for height in part.iter(w("trHeight")):
            if height.get(w("hRule")) == "exact":
                height.set(w("hRule"), "atLeast")
    check_leftovers(doc, SAMPLE_WORDS)
    doc.save(str(dst))


# ---------------------------------------------------------------- Excel templates

PARTY_LINES = (
    "{{ %(p)s.address }}"
    "{%% if %(p)s.tax_number %%}\nAdószám: {{ %(p)s.tax_number }}{%% endif %%}"
    "{%% if %(p)s.eu_vat_number %%}\nKözösségi adószám: {{ %(p)s.eu_vat_number }}{%% endif %%}"
    "{%% if %(p)s.bank_account %%}\nBankszámla: {{ %(p)s.bank_account }}{%% endif %%}"
)
NOTES_LINES = "{{ notes|join('\n') }}"
MONEY = "{{ %s }} {{ currency }}"


def if_value(label: str, key: str) -> str:
    return f"{{% if {key} %}}{label}{{% endif %}}"


# Per template: cell values (original addresses), ranges whose formats are copied first,
# rows deleted afterwards (bottom-up, as Excel shifts the rest).
XLSX: dict[str, dict[str, Any]] = {
    "excel1": {
        "name": "Számla (Excel gallery, TM89309507)",
        "copy": [],
        "shrink": ["B2"],
        "merge": ["B20:C20"],  # notes: the full width, so a long note wraps less
        "values": {
            "B2": "{{ seller.name }}",
            "B3": PARTY_LINES % {"p": "seller"},
            "B4": "{{ title|upper }} SORSZÁMA: {{ invoice_number }}",
            "B5": "Kelte: {{ issue_date }}"
            "{% if delivery_date %}  |  Teljesítés: {{ delivery_date }}{% endif %}"
            "{% if due_date %}  |  Fizetési határidő: {{ due_date }}{% endif %}",
            "B6": "VEVŐ",
            "C6": "FIZETÉS",
            "B7": "{{ buyer.name }}",
            "C7": "{% if payment %}Fizetési mód: {{ payment }}{% endif %}",
            "B8": "{{ buyer.address }}",
            "C8": "Pénznem: {{ currency }}",
            "B9": "{% if buyer.tax_number %}Adószám: {{ buyer.tax_number }}{% endif %}"
            "{% if buyer.eu_vat_number %}\nKözösségi adószám: {{ buyer.eu_vat_number }}{% endif %}"
            "{% if buyer.bank_account %}\nBankszámla: {{ buyer.bank_account }}{% endif %}",
            "B10": "TÉTEL",
            "C10": "NETTÓ ÖSSZEG",
            "B11": "{{ item.description }}\n{{ item.quantity }} {{ item.unit or '' }} × "
            "{{ item.unit_price }}, ÁFA {{ item.vat_rate }}"
            "{% if item.vat %}: {{ item.vat }}{% endif %}",
            "C11": "{{ item.net }}{% if item.gross %}\nbruttó {{ item.gross }}{% endif %}",
            "B16": "Nettó összesen",
            "C16": MONEY % "total_net",
            "B17": "ÁFA",
            "C17": MONEY % "total_vat",
            "B19": "FIZETENDŐ ÖSSZESEN",
            "C19": MONEY % "total_gross",
            "B20": NOTES_LINES,
            "B21": "",
            "B22": "",
        },
        "delete": ["18:18", "12:15"],
    },
    "excel2": {
        "name": "Tételes számla (Excel gallery, TM03107633)",
        "copy": [],
        "values": {
            "B1": "{{ title|upper }}",
            "C1": "{{ invoice_number }}",
            "B2": "Kelte: {{ issue_date }}",
            "D2": MONEY % "total_gross",
            "F2": "",
            "G2": "",
            "B3": if_value("FIZETÉSI HATÁRIDŐ:", "due_date"),
            "C3": "{{ due_date or '' }}",
            "F3": "",
            "G3": "",
            "B4": "{{ buyer.name }}",
            "B5": "{{ buyer.address or '' }}",
            "B6": "{% if buyer.tax_number %}Adószám: {{ buyer.tax_number }}{% endif %}",
            "B7": "{% if buyer.eu_vat_number %}"
            "Közösségi adószám: {{ buyer.eu_vat_number }}{% endif %}",
            "D4": "{{ seller.name }}",
            "D5": "{{ seller.address or '' }}",
            "D6": "{% if seller.tax_number %}Adószám: {{ seller.tax_number }}{% endif %}",
            "B8": "MENNYISÉG",
            "C8": "MEGNEVEZÉS",
            "D8": "EGYSÉGÁR",
            "E8": "NETTÓ ÖSSZEG",
            "B9": "{{ item.quantity }} {{ item.unit or '' }}",
            "C9": "{{ item.description }}\nÁFA {{ item.vat_rate }}"
            "{% if item.vat %}: {{ item.vat }}{% endif %}",
            "D9": "{{ item.unit_price }}",
            "E9": "{{ item.net }}{% if item.gross %}\nbruttó {{ item.gross }}{% endif %}",
            "B25": "Nettó összesen",
            "E25": MONEY % "total_net",
            "B26": "ÁFA",
            "E26": MONEY % "total_vat",
            "B27": "Fizetendő összesen",
            "E27": MONEY % "total_gross",
            "B28": "FIZETÉSI ADATOK",
            "B29": if_value("Fizetési mód:", "payment"),
            "C29": "{{ payment or '' }}",
            "B30": "Pénznem:",
            "C30": "{{ currency }}",
            "B31": if_value("Teljesítés:", "delivery_date"),
            "C31": "{{ delivery_date or '' }}",
            "B32": if_value("Bankszámla:", "seller.bank_account"),
            "C32": "{{ seller.bank_account or '' }}",
            "B33": "",
            "C33": "",
            "B34": "",
            "C34": "",
            "E28": "EGYÉB ADATOK",
            "E29": "{% if seller.eu_vat_number %}"
            "Eladó közösségi adószáma: {{ seller.eu_vat_number }}{% endif %}",
            "E30": "{% if buyer.bank_account %}"
            "Vevő bankszámlája: {{ buyer.bank_account }}{% endif %}",
            "E31": "",
            "E32": "",
            "E33": "",
            "E34": "",
            "B35": NOTES_LINES,
        },
        "delete": ["24:24", "10:23"],
        # The settings-link column G stays out of the page (a print area would not grow with
        # the inserted item rows).
        "hide_cols": "G:H",
        "merge": ["B35:E35"],
    },
    "excel4": {
        "name": "Számla (Excel gallery, TM00000041)",
        # B2 to C2:C3: deleting the sample hyperlinks there also cleared their grey fill.
        "copy": [("B26:E26", "B27"), ("D4:E4", "D5:E5"), ("D4:E4", "D6:E6"), ("B2", "C2:C3")],
        "values": {
            "B1": "{{ seller.name }}",
            "E1": "{{ title|upper }}",
            "B2": "{{ seller.address or '' }}",
            "B3": "{% if seller.tax_number %}Adószám: {{ seller.tax_number }}{% endif %}",
            "B4": "{% if seller.eu_vat_number %}"
            "Közösségi adószám: {{ seller.eu_vat_number }}{% endif %}",
            "C2": "",
            "C3": "",
            "C4": "{% if seller.bank_account %}Bankszámla: {{ seller.bank_account }}{% endif %}",
            "D2": "Számla száma:",
            "E2": "{{ invoice_number }}",
            "D3": "Kelte:",
            "E3": "{{ issue_date }}",
            "D4": if_value("Fizetési határidő:", "due_date"),
            "E4": "{{ due_date or '' }}",
            "D5": if_value("Teljesítés:", "delivery_date"),
            "E5": "{{ delivery_date or '' }}",
            "D6": "Pénznem:",
            "E6": "{{ currency }}",
            "B7": "VEVŐ:",
            "C7": "{{ buyer.name }}",
            "C8": PARTY_LINES % {"p": "buyer"},
            "C9": "",
            "D7": if_value("FIZETÉSI MÓD:", "payment"),
            "E7": "{{ payment or '' }}",
            "E8": "",
            "E9": "",
            "B11": "MENNYISÉG",
            "C11": "LEÍRÁS",
            "D11": "EGYSÉGÁR",
            "E11": "NETTÓ ÖSSZEG",
            "B12": "{{ item.quantity }} {{ item.unit or '' }}",
            "C12": "{{ item.description }}\nÁFA {{ item.vat_rate }}"
            "{% if item.vat %}: {{ item.vat }}{% endif %}",
            "D12": "{{ item.unit_price }}",
            "E12": "{{ item.net }}{% if item.gross %}\nbruttó {{ item.gross }}{% endif %}",
            "B25": NOTES_LINES,
            "D25": "NETTÓ",
            "E25": MONEY % "total_net",
            "B26": "Köszönjük a vásárlást!",
            "D26": "ÁFA",
            "E26": MONEY % "total_vat",
            "B27": "",
            "D27": "FIZETENDŐ",
            "E27": MONEY % "total_gross",
        },
        "merge": ["B25:C25"],
        "delete": ["13:24"],
    },
}


def adapt_xlsx(src: Path, dst: Path, spec: dict[str, Any]) -> None:
    import win32com.client  # Windows only

    app = win32com.client.DispatchEx("Excel.Application")  # type: ignore[no-untyped-call]
    app.Visible = False
    app.DisplayAlerts = False
    try:
        wb = app.Workbooks.Open(str(src.resolve()))
        ws = wb.Worksheets(1)
        while wb.Worksheets.Count > 1:
            wb.Worksheets(2).Delete()
        for lo in list(ws.ListObjects):
            lo.Unlist()
        ws.Hyperlinks.Delete()
        for source, target in spec["copy"]:
            ws.Range(source).Copy(ws.Range(target))
        for addr, value in spec["values"].items():
            c = ws.Range(addr)
            c.Value = value or None
            if "\n" in value or "join(" in value:
                c.WrapText = True
        for addr in spec.get("merge", []):
            ws.Range(addr).Merge()
            ws.Range(addr).WrapText = True
            ws.Range(addr).VerticalAlignment = -4160  # xlTop
        for addr in spec.get("shrink", []):
            ws.Range(addr).ShrinkToFit = True
        for rows in spec["delete"]:
            ws.Rows(rows).Delete()
        for name in [n.Name for n in wb.Names]:
            # Built-in names (print areas) may refuse; they hold no formulas.
            with contextlib.suppress(Exception):
                wb.Names(name).Delete()
        formulas = [
            c.Address for c in ws.UsedRange.Cells if c.HasFormula and str(c.Formula)[:1] == "="
        ]
        if formulas:
            raise ValueError(f"{src}: formulas left in {formulas}")
        ps = ws.PageSetup
        if "hide_cols" in spec:
            ws.Columns(spec["hide_cols"]).Hidden = True
        ps.Zoom = False
        ps.FitToPagesWide = 1
        ps.FitToPagesTall = False
        dst.unlink(missing_ok=True)
        wb.SaveAs(str(dst.resolve()), FileFormat=51)  # xlOpenXMLWorkbook
        wb.Close(False)
    finally:
        app.Quit()


# ---------------------------------------------------------------- SOURCE.md

LICENSE_NOTE = (
    "Microsoft Office template, free to use with Office; its license does not allow "
    "redistribution, so original.* and template.* are git-ignored and kept locally only."
)


def gallery_name(src: Path) -> str:
    app = zipfile.ZipFile(src).read("docProps/app.xml").decode("utf-8")
    m = re.search(r"<Template>([^<]+)</Template>", app)
    return m.group(1) if m else "unknown"


EXTRA_CHANGES = {
    "word5": " Kerning turned off (Word otherwise writes accented letters as letter plus a "
    "separate accent, which no PDF text reader recovers) and the title, printed in the bar's "
    "own colour in the original, made white.",
}


def source_md(template_id: str, src: Path, app_name: str, name: str) -> str:
    return (
        f"# {template_id}\n\n"
        f"- Origin: Microsoft {app_name} template gallery ({app_name} -> New -> search "
        f'"számla"), {name}, saved unfilled as `{src.name}` on 2026-12-10\n'
        f"- License: {LICENSE_NOTE}\n"
        "- Changes: placeholders replaced by Jinja tags of the shared context, labels translated "
        "or relabelled for the fields a Hungarian invoice needs, spare item and shipping rows "
        "removed (scripts/adapt_office_templates.py). Layout, fonts and colours are the "
        f"template's own.{EXTRA_CHANGES.get(template_id, '')}\n"
    )


def main(templates_dir: Path) -> None:
    for template_id, edit in WORD.items():
        src = templates_dir / template_id / "original.docx"
        adapt_docx(src, src.with_name("template.docx"), edit)
        name = f"'{gallery_name(src)}'"
        md = source_md(template_id, src, "Word", name)
        (src.parent / "SOURCE.md").write_text(md, encoding="utf-8", newline="\n")
        print(f"{template_id}: template.docx")
    for template_id, spec in XLSX.items():
        src = templates_dir / template_id / "original.xlsx"
        adapt_xlsx(src, src.with_name("template.xlsx"), spec)
        md = source_md(template_id, src, "Excel", spec["name"])
        (src.parent / "SOURCE.md").write_text(md, encoding="utf-8", newline="\n")
        print(f"{template_id}: template.xlsx")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
