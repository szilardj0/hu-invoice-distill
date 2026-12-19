"""Data cards for the hand-made test set (SPEC §5.3).

The user types each card into a real tool (a Word or Excel template, an online invoice
generator, an e-mail) and exports the result. The card's record is the gold label, so labels
start exact; the checker then compares each exported text with its label.

Cards come from record indices far beyond the training range (HandmadeConfig.index_offset), so
no card invoice can appear in train/val.
"""

import html
import random
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from hu_invoice.config import GenerationConfig, HandmadeCategory, HandmadeConfig
from hu_invoice.generator.formatting import format_amount, format_date, format_quantity
from hu_invoice.generator.records import GeneratedRecord, generate_record
from hu_invoice.generator.render import PAYMENT_TEXT, legal_notes
from hu_invoice.schema import Invoice, Party

_FOREIGN_SCENARIOS = frozenset(
    {"eu_goods", "eu_services", "eu_other", "export_goods", "third_country", "intl_other"}
)
_EXEMPT_CODES = frozenset({"AAM", "TAM"})

CATEGORY_TESTS: dict[HandmadeCategory, Callable[[GeneratedRecord], bool]] = {
    "storno": lambda r: r.invoice.invoice_type == "storno",
    "modifying": lambda r: r.invoice.invoice_type == "modifying",
    "advance": lambda r: r.invoice.invoice_type == "advance",
    "foreign_currency": lambda r: r.invoice.currency != "HUF",
    "foreign_buyer": lambda r: r.scenario in _FOREIGN_SCENARIOS,
    "vat_exempt": lambda r: any(li.vat_rate in _EXEMPT_CODES for li in r.invoice.line_items),
    "long": lambda r: len(r.invoice.line_items) >= 8,
    "missing_optional": lambda r: r.dropped_optional,
    "private_buyer": lambda r: r.private_buyer,
    "domestic_normal": lambda r: r.scenario == "domestic" and r.invoice.invoice_type == "normal",
}


@dataclass(frozen=True)
class Card:
    card_id: str
    layout: str
    category: HandmadeCategory
    record: GeneratedRecord
    payment_text: str | None
    notes: tuple[str, ...]


def select_records(
    cfg: HandmadeConfig, gen: GenerationConfig
) -> list[tuple[HandmadeCategory, GeneratedRecord]]:
    """Fill each category's quota, in config order, from held-out record indices."""
    left = dict(cfg.quotas)
    chosen: list[tuple[HandmadeCategory, GeneratedRecord]] = []
    index = cfg.index_offset
    while any(left.values()):
        record = generate_record(gen, index)
        index += 1
        if len(record.invoice.line_items) > cfg.max_line_items:
            continue
        category = next((c for c, n in left.items() if n and CATEGORY_TESTS[c](record)), None)
        if category is not None:
            left[category] -= 1
            chosen.append((category, record))
        if index - cfg.index_offset > 1_000_000:  # pragma: no cover - a config error
            raise ValueError(f"Could not fill the quotas: {left}")
    return chosen


def make_cards(cfg: HandmadeConfig, gen: GenerationConfig) -> list[Card]:
    """Cards in a seeded random order, so each layout gets a mix of categories."""
    chosen = select_records(cfg, gen)
    random.Random(cfg.seed).shuffle(chosen)
    cards = []
    for i, (category, record) in enumerate(chosen):
        rng = random.Random(f"{cfg.seed}:{record.record_id}:card")
        inv = record.invoice
        payment = rng.choice(PAYMENT_TEXT[inv.payment_method]) if inv.payment_method else None
        cards.append(
            Card(
                card_id=f"hm-{i + 1:03d}",
                layout=f"L{i // cfg.cards_per_layout + cfg.first_layout:02d}",
                category=category,
                record=record,
                payment_text=payment,
                notes=tuple(legal_notes(inv, rng, "space_comma")),
            )
        )
    return cards


# ---------------------------------------------------------------- printable HTML

_TYPE_TITLE = {
    "normal": "Számla",
    "storno": "Sztornó számla",
    "modifying": "Módosító számla",
    "advance": "Előlegszámla",
}
_PHRASES = {
    "AAM": "Alanyi adómentes",
    "TAM": "Tárgyi adómentes",
    "FAD": "Fordított adózás",
    "KBAET": "Közösségen belüli adómentes értékesítés",
}
_SKIP = '<span class="skip">(nincs, ne írd rá)</span>'


def _money(inv: Invoice, value: Decimal | None) -> str:
    if value is None:
        return _SKIP
    return format_amount(value, "space_comma", 0 if inv.currency == "HUF" else 2)


def _rate(code: str) -> str:
    if code.isdigit():
        return f"{code}%"
    phrase = _PHRASES.get(code)
    return f"{code} <small>(vagy: „{phrase}”)</small>" if phrase else code


def _party_rows(title: str, p: Party) -> str:
    def row(label: str, value: str | None) -> str:
        shown = _SKIP if value is None else html.escape(value)
        return f"<tr><th>{label}</th><td>{shown}</td></tr>"

    return (
        f"<h3>{title}</h3><table class='kv'>"
        + row("Név", p.name)
        + row("Cím", p.address)
        + row("Adószám", p.tax_number)
        + row("Közösségi adószám", p.eu_vat_number)
        + row("Bankszámlaszám", p.bank_account)
        + "</table>"
    )


def card_html(card: Card) -> str:
    inv = card.record.invoice

    def date_text(key: str) -> str:
        d = getattr(inv, key)
        return _SKIP if d is None else format_date(d, "dotted")

    items = "".join(
        "<tr>"
        f"<td>{html.escape(li.description)}</td>"
        f"<td class='n'>{format_quantity(li.quantity, 'space_comma')}</td>"
        f"<td>{html.escape(li.unit) if li.unit else _SKIP}</td>"
        f"<td class='n'>{_money(inv, li.unit_price_net)}</td>"
        f"<td>{_rate(li.vat_rate)}</td>"
        f"<td class='n'>{_money(inv, li.net_amount)}</td>"
        f"<td class='n'>{_money(inv, li.vat_amount)}</td>"
        f"<td class='n'>{_money(inv, li.gross_amount)}</td>"
        "</tr>"
        for li in inv.line_items
    )
    notes = "".join(f"<li>{html.escape(n)}</li>" for n in card.notes)
    payment = _SKIP if card.payment_text is None else card.payment_text
    return f"""
<section class="card">
  <div class="head"><span class="id">{card.card_id}</span>
    <span class="layout">Elrendezés: <b>{card.layout}</b></span>
    <span class="title">{_TYPE_TITLE[inv.invoice_type]} · {inv.currency}</span></div>
  <table class="kv">
    <tr><th>Számla sorszáma</th><td>{html.escape(inv.invoice_number)}</td></tr>
    <tr><th>Kelt (kiállítás)</th><td>{date_text("issue_date")}</td></tr>
    <tr><th>Teljesítés</th><td>{date_text("delivery_date")}</td></tr>
    <tr><th>Fizetési határidő</th><td>{date_text("due_date")}</td></tr>
    <tr><th>Fizetési mód</th><td>{payment}</td></tr>
    <tr><th>Pénznem</th><td>{inv.currency}</td></tr>
  </table>
  <div class="parties">{_party_rows("Eladó", inv.seller)}{_party_rows("Vevő", inv.buyer)}</div>
  <h3>Tételek</h3>
  <table class="items">
    <tr><th>Megnevezés</th><th>Menny.</th><th>Egység</th><th>Nettó egységár</th><th>ÁFA</th>
      <th>Nettó</th><th>ÁFA összeg</th><th>Bruttó</th></tr>
    {items}
  </table>
  <table class="kv totals">
    <tr><th>Nettó összesen</th><td>{_money(inv, inv.total_net)}</td></tr>
    <tr><th>ÁFA összesen</th><td>{_money(inv, inv.total_vat)}</td></tr>
    <tr><th>Fizetendő (bruttó)</th><td>{_money(inv, inv.total_gross)}</td></tr>
  </table>
  {f"<h3>Megjegyzés (írd rá szó szerint)</h3><ul>{notes}</ul>" if notes else ""}
</section>"""


_CSS = """
body { font-family: Arial, sans-serif; font-size: 11pt; margin: 1.5cm; }
.card { page-break-after: always; border: 1px solid #999; padding: 12px; margin-bottom: 24px; }
.head { display: flex; gap: 24px; align-items: baseline; border-bottom: 2px solid #333; }
.id { font-size: 20pt; font-weight: bold; } .layout { font-size: 13pt; }
.title { margin-left: auto; font-weight: bold; }
table { border-collapse: collapse; margin: 6px 0; }
.kv th { text-align: left; padding: 2px 12px 2px 0; font-weight: normal; color: #555; }
.items th, .items td { border: 1px solid #bbb; padding: 3px 6px; }
.n { text-align: right; white-space: nowrap; }
.parties { display: flex; gap: 40px; } .skip { color: #b00; font-size: 9pt; }
h3 { margin: 10px 0 2px; font-size: 11pt; }
"""


def cards_document(cards: list[Card]) -> str:
    body = "\n".join(line.rstrip() for line in "".join(map(card_html, cards)).splitlines())
    return (
        "<!DOCTYPE html><html lang='hu'><head><meta charset='utf-8'>"
        f"<title>Adatlapok ({len(cards)})</title><style>{_CSS}</style></head>"
        f"<body>{body}</body></html>\n"
    )
