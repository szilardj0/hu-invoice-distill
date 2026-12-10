"""Turn the Invoice Ninja designs (MIT, github.com/invoiceninja/designs) into test-set templates.

All nine designs share one skeleton (elements with ids company-details, client-details,
entity-details, product-table, product-table-footer, ...) and differ in markup order and CSS.
This script keeps each design's markup and stylesheet, translates the labels to Hungarian and
replaces the sample values with Jinja tags of the shared context (templates_external/README.md).

Usage: uv run python scripts/adapt_invoiceninja.py <designs checkout> templates_external
"""

import re
import sys
from copy import deepcopy
from pathlib import Path

from lxml import etree
from lxml import html as lhtml

DESIGNS = (
    "bold",
    "business",
    "clean",
    "creative",
    "elegant",
    "hipster",
    "modern",
    "plain",
    "playful",
)

ENTITY_ROWS = [
    ("Számla sorszáma", "invoice_number"),
    ("Kelt", "issue_date"),
    ("Teljesítés", "delivery_date"),
    ("Fizetési határidő", "due_date"),
    ("Fizetési mód", "payment"),
]
COLUMNS = [
    ("Megnevezés", "item.description"),
    ("Menny.", "item.quantity"),
    ("Egység", 'item.unit or ""'),
    ("Nettó egységár", "item.unit_price"),
    ("ÁFA", "item.vat_rate"),
    ("Nettó", "item.net"),
    ("ÁFA összeg", 'item.vat or ""'),
    ("Bruttó", 'item.gross or ""'),
]
TOTALS = [
    ("Nettó összesen", "total_net"),
    ("ÁFA összesen", "total_vat"),
    ("Fizetendő", "total_gross"),
]
# Static labels found outside the replaced blocks.
TRANSLATE = {
    "From:": "Eladó:",
    "To:": "Vevő:",
    "Invoice": "{{ title }}",
    "Invoice issued to:": "Vevő:",
    "Invoice from:": "Eladó:",
    "Balance due": "Vevő",
    "Details": "Adatok",
    "Thanks!": "Köszönjük!",
    "#1423": "#{{ invoice_number }}",
}
SELLER_NAME_TEXTS = {"Invoice Ninja", "Ninja Sample"}
LEFTOVERS = re.compile(
    r"Ninja|Lorem|Wong|Wall Street|\$|R\d|Subtotal|Balance|Invoice\b|PO Number|Details|Thanks|#\d"
)


def _marker(n: int) -> str:
    return f"@@JINJA{n}@@"


class Adapter:
    def __init__(self) -> None:
        self.snippets: list[str] = []

    def put(self, parent: etree._Element, snippet: str) -> None:
        """Replace parent's children with a marker that becomes `snippet` after serialization."""
        for child in list(parent):
            parent.remove(child)
        parent.text = _marker(len(self.snippets))
        self.snippets.append(snippet)

    @staticmethod
    def shell(el: etree._Element) -> str:
        """el's own tag and attributes around a @@BODY@@ placeholder."""
        copy = deepcopy(el)
        for child in list(copy):
            copy.remove(child)
        copy.text = "@@BODY@@"
        copy.tail = None
        return lhtml.tostring(copy, encoding="unicode")

    def lines(self, parent: etree._Element, lines: list[tuple[str | None, str]]) -> None:
        """One child (same tag as the first) per (condition, Jinja content) line."""
        child = self.shell(parent[0]) if len(parent) else "<span>@@BODY@@</span>"
        out = []
        for cond, content in lines:
            row = child.replace("@@BODY@@", content)
            out.append(f"{{% if {cond} %}}{row}{{% endif %}}" if cond else row)
        self.put(parent, "\n".join(out))

    def pairs(self, container: etree._Element, rows: list[tuple[str, str]], total: bool) -> None:
        """Label/value rows shaped like the container's first row (tr of th, or span of spans)."""
        first = container[0]
        cells = [c for c in first if isinstance(c.tag, str)]
        row, label, value = self.shell(first), self.shell(cells[0]), self.shell(cells[1])
        out = []
        for text, key in rows:
            body = (
                label.replace("@@BODY@@", text)
                + "\n"
                + value.replace("@@BODY@@", f"{{{{ {key} }}}}")
            )
            out.append(f"{{% if {key} %}}{row.replace('@@BODY@@', body)}{{% endif %}}")
        if total:
            body = (
                label.replace("@@BODY@@", "Fizetendő")
                + "\n"
                + value.replace("@@BODY@@", "{{ total_gross }} {{ currency }}")
            )
            out.append(row.replace("@@BODY@@", body))
        self.put(container, "\n".join(out))


def adapt(source: Path) -> str:
    doc = lhtml.parse(str(source)).getroot()
    a = Adapter()

    for comment in doc.xpath("//comment()"):
        comment.getparent().remove(comment)
    for img in doc.xpath("//img"):
        img.getparent().remove(img)
    for title in doc.xpath("//title"):
        title.text = "Számla"
    doc.set("lang", "hu")
    head = doc.find("head")
    head.insert(0, etree.fromstring('<base href="@@BASE@@"/>'))

    company = doc.get_element_by_id("company-details", None)
    address = doc.get_element_by_id("company-address")
    seller = [
        ("seller.tax_number", "Adószám: {{ seller.tax_number }}"),
        ("seller.eu_vat_number", "Közösségi adószám: {{ seller.eu_vat_number }}"),
        ("seller.bank_account", "Bankszámla: {{ seller.bank_account }}"),
    ]
    if company is not None:
        a.lines(company, [(None, "{{ seller.name }}"), *seller])
        a.lines(address, [(None, "{{ line }}")])
    else:
        a.lines(address, [(None, "{{ line }}"), *seller])
    # Address lines loop: wrap the single templated child in a for loop.
    idx = int(address.text.strip("@JINA"))
    a.snippets[idx] = a.snippets[idx].replace(
        a.snippets[idx].split("\n")[0],
        "{% for line in seller.address_lines %}" + a.snippets[idx].split("\n")[0] + "{% endfor %}",
        1,
    )

    client = doc.get_element_by_id("client-details")
    first = a.shell(client[0])
    buyer = [
        first.replace("@@BODY@@", "{{ buyer.name }}"),
        "{% for line in buyer.address_lines %}"
        + first.replace("@@BODY@@", "{{ line }}")
        + "{% endfor %}",
        "{% if buyer.tax_number %}"
        + first.replace("@@BODY@@", "Adószám: {{ buyer.tax_number }}")
        + "{% endif %}",
        "{% if buyer.eu_vat_number %}"
        + first.replace("@@BODY@@", "Közösségi adószám: {{ buyer.eu_vat_number }}")
        + "{% endif %}",
        "{% if buyer.bank_account %}"
        + first.replace("@@BODY@@", "Bankszámla: {{ buyer.bank_account }}")
        + "{% endif %}",
    ]
    a.put(client, "\n".join(buyer))

    entity = doc.get_element_by_id("entity-details", None)
    if entity is None:
        entity = doc.find_class("entity-details-wrapper")[0]
    rows = entity.find("tbody") if entity.find("tbody") is not None else entity
    # Designs without an "Invoice" heading get the document title as their first entity row:
    # the invoice type (storno, modifying, advance) must be on the page.
    has_title = any(
        (el.text or "").strip() == "Invoice" for el in doc.iter() if isinstance(el.tag, str)
    )
    entity_rows = ENTITY_ROWS if has_title else [("Bizonylat", "title"), *ENTITY_ROWS]
    a.pairs(rows, entity_rows, total=True)

    table = doc.get_element_by_id("product-table")
    thead = table.find("thead")
    head_row = thead.find("tr") if thead.find("tr") is not None else thead
    th = a.shell(head_row.find("th"))
    a.put(head_row, "".join(th.replace("@@BODY@@", label) for label, _ in COLUMNS))
    tbody = table.find("tbody")
    tr = a.shell(tbody.find("tr"))
    td = a.shell(tbody.find("tr").find("td"))
    cells = "".join(td.replace("@@BODY@@", f"{{{{ {expr} }}}}") for _, expr in COLUMNS)
    a.put(tbody, "{% for item in items %}" + tr.replace("@@BODY@@", cells) + "{% endfor %}")
    tfoot = table.find("tfoot")
    if tfoot is not None:
        table.remove(tfoot)

    footer = doc.get_element_by_id("product-table-footer")
    notes_row, total_row = footer[0], footer[1]
    notes = a.shell(notes_row).replace(
        "@@BODY@@",
        a.shell(notes_row[0]).replace("@@BODY@@", "{% for n in notes %}{{ n }}<br>{% endfor %}")
        + "<span></span><span></span>",
    )
    spans = [c for c in total_row if isinstance(c.tag, str)]
    blank, label, value = (a.shell(s) for s in spans[:3])
    totals = [
        a.shell(total_row).replace(
            "@@BODY@@",
            blank.replace("@@BODY@@", "")
            + label.replace("@@BODY@@", text)
            + value.replace("@@BODY@@", f"{{{{ {key} }}}} {{{{ currency }}}}"),
        )
        for text, key in TOTALS
    ]
    a.put(footer, "{% if notes %}" + notes + "{% endif %}\n" + "\n".join(totals))

    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in ("text", "tail"):
            value = getattr(el, attr)
            if value and value.strip() in SELLER_NAME_TEXTS:
                setattr(el, attr, value.replace(value.strip(), "{{ seller.name }}"))
            elif value and value.strip() in TRANSLATE:
                setattr(el, attr, value.replace(value.strip(), TRANSLATE[value.strip()]))

    out = "<!DOCTYPE html>\n" + lhtml.tostring(doc, encoding="unicode")
    for n, snippet in enumerate(a.snippets):
        out = out.replace(_marker(n), snippet)
    out = out.replace("@@BASE@@", "{{ base_href }}")
    leftover = LEFTOVERS.findall(re.sub(r"<[^>]+>|\{[{%][^}]*[}%]\}", " ", out))
    if leftover:
        raise SystemExit(f"{source}: sample text left over: {sorted(set(leftover))}")
    return out + "\n"


def copy_text(src: Path, dst: Path) -> None:
    """Copy a text file with LF line endings, no trailing spaces and one final newline."""
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    dst.write_text("\n".join(lines).strip("\n") + "\n", encoding="utf-8", newline="\n")


def tidy(html: str) -> str:
    lines = [line.rstrip() for line in html.replace("\r\n", "\n").split("\n")]
    return "\n".join(lines).strip("\n") + "\n"


SOURCE_MD = """# invoiceninja-{design}

- Origin: https://github.com/invoiceninja/designs ({design}/), commit {commit}
- License: MIT (see LICENSE in this directory)
- Changes: labels translated to Hungarian, sample values replaced by Jinja tags, logo image and
  comments removed, entity rows/columns set to the shared context
  (scripts/adapt_invoiceninja.py). Markup order and the stylesheet are the design's own.
"""


def main(checkout: Path, out_dir: Path, commit: str) -> None:
    for design in DESIGNS:
        target = out_dir / f"invoiceninja-{design}"
        target.mkdir(parents=True, exist_ok=True)
        html = adapt(checkout / design / f"{design}.html")
        (target / "template.html").write_text(tidy(html), encoding="utf-8", newline="\n")
        copy_text(checkout / design / f"{design}.css", target / f"{design}.css")
        copy_text(checkout / "LICENSE", target / "LICENSE")
        (target / "SOURCE.md").write_text(
            SOURCE_MD.format(design=design, commit=commit), encoding="utf-8", newline="\n"
        )
        print(f"{target}: ok")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
