"""Render ground-truth records to invoice text with Jinja templates (SPEC §5.2).

Layout lives in `templates/*.j2`; this module prepares what every layout shares: formatted
values in the render's number/date style, label synonyms, the item table, party blocks and
the legally required notes. Each render is seeded by (record id, template id, variant).

Rendering rule that keeps labels checkable: table columns are separated by at least two spaces
(or by `|` / `;`), so a single space between digits always means a thousands separator.
"""

import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import jinja2

from hu_invoice.generator import vocab
from hu_invoice.generator.formatting import (
    DATE_STYLES,
    NUMBER_STYLES,
    format_amount,
    format_date,
    format_quantity,
)
from hu_invoice.generator.records import GeneratedRecord
from hu_invoice.schema import Invoice, LineItem, Party

TEMPLATE_DIR = Path(__file__).parent / "templates"
_HUMAN_NUMBERS = ("space_comma", "dot_comma", "plain_comma")
_HUMAN_DATES = ("dotted", "spaced", "long")


@dataclass(frozen=True)
class TemplateSpec:
    template_id: str
    family: str  # layouts in one family look alike; splits hold out whole families' members
    number_styles: tuple[str, ...] = _HUMAN_NUMBERS
    date_styles: tuple[str, ...] = _HUMAN_DATES


TEMPLATES = (
    TemplateSpec("classic_a", "classic"),
    TemplateSpec("classic_b", "classic"),
    TemplateSpec("classic_boxed", "classic"),
    TemplateSpec("classic_vat_summary", "classic"),
    TemplateSpec("classic_footer_bank", "classic"),
    TemplateSpec("two_col_header", "two_column"),
    TemplateSpec("two_col_meta_right", "two_column"),
    TemplateSpec("two_col_buyer_first", "two_column"),
    TemplateSpec("receipt_narrow", "receipt"),
    TemplateSpec("receipt_compact", "receipt"),
    TemplateSpec("export_kv", "export", NUMBER_STYLES, ("iso", "dotted")),
    TemplateSpec("export_csv", "export", ("plain_comma", "plain_dot"), ("iso", "dotted")),
    TemplateSpec("export_pipe", "export", NUMBER_STYLES, DATE_STYLES),
    TemplateSpec("export_fixed", "export", ("space_comma", "plain_dot"), ("iso",)),
    TemplateSpec("letter_freelancer", "letter"),
    TemplateSpec("letter_email", "letter"),
    TemplateSpec("letter_numbered", "letter"),
)
# Layouts for the v2 training data. Kept out of TEMPLATES on purpose: rendering, the template
# choice per record and the rng sequence of the v1 data depend on that tuple. They join the
# training pool only when a data config lists them as extras.
EXTRA_TEMPLATES = (
    TemplateSpec("letterhead_left_buyer", "letterhead"),
    TemplateSpec("letterhead_window", "letterhead"),
    TemplateSpec("letterhead_compact", "letterhead"),
)
TEMPLATES_BY_ID = {t.template_id: t for t in (*TEMPLATES, *EXTRA_TEMPLATES)}


@dataclass(frozen=True)
class Rendered:
    record_id: str
    template_id: str
    family: str
    number_style: str
    date_style: str
    text: str


# ---------------------------------------------------------------- wording

LABELS: dict[str, tuple[str, ...]] = {
    "seller": ("Eladó", "Szállító", "Kiállító", "Számlakibocsátó"),
    "buyer": ("Vevő", "Megrendelő", "Vásárló"),
    "invoice_number": ("Számla sorszáma", "Sorszám", "Számlaszám"),
    "issue_date": ("Számla kelte", "Kiállítás dátuma", "Kelt"),
    "delivery_date": ("Teljesítés dátuma", "Teljesítés kelte", "Teljesítés napja"),
    "due_date": ("Fizetési határidő", "Esedékesség", "Határidő"),
    "payment_method": ("Fizetési mód", "Fizetés módja"),
    "currency": ("Pénznem", "Devizanem"),
    "tax_number": ("Adószám",),
    "eu_vat_number": ("Közösségi adószám", "EU adószám", "Uniós adószám"),
    "bank_account": ("Bankszámlaszám", "Bankszámla", "Pénzforgalmi számlaszám"),
    "description": ("Megnevezés", "Termék/szolgáltatás", "Tétel"),
    "quantity": ("Menny.", "Mennyiség"),
    "unit": ("Egység", "Me.", "M.e."),
    "unit_price": ("Egységár", "Nettó egységár"),
    "vat_rate": ("ÁFA", "Áfakulcs", "ÁFA %"),
    "net": ("Nettó", "Nettó érték", "Nettó ár"),
    "vat": ("ÁFA", "ÁFA összeg", "Áfa érték"),
    "gross": ("Bruttó", "Bruttó érték", "Bruttó ár"),
    "total_net": ("Nettó összesen", "Összesen nettó"),
    "total_vat": ("ÁFA összesen", "Áfa összesen"),
    "total_gross": ("Fizetendő", "Bruttó összesen", "Végösszeg", "Fizetendő összeg"),
}
TITLES = {
    "normal": ("SZÁMLA", "Számla"),
    "storno": ("SZTORNÓ SZÁMLA", "Érvénytelenítő számla (sztornó)"),
    "modifying": ("MÓDOSÍTÓ SZÁMLA", "Helyesbítő számla"),
    "advance": ("ELŐLEGSZÁMLA", "Előlegszámla"),
}
PAYMENT_TEXT = {
    "bank_transfer": ("Átutalás", "Banki átutalás"),
    "cash": ("Készpénz",),
    "card": ("Bankkártya", "Kártya"),
    "other": ("Utánvét", "Kompenzáció", "Egyéb"),
}
CURRENCY_TEXT = {"HUF": ("Ft", "HUF"), "EUR": ("EUR", "€"), "USD": ("USD", "$")}
VAT_NOTES = {
    "AAM": "Alanyi adómentes.",
    "TAM": "Tárgyi adómentes (Áfa tv. 85. §).",
    "FAD": "Fordított adózás (Áfa tv. 142. §), az adót a vevő fizeti.",
    "KBAET": "Adómentes Közösségen belüli termékértékesítés (Áfa tv. 89. §).",
    "KBAUK": "Új közlekedési eszköz adómentes Közösségen belüli értékesítése.",
    "EAM": "Adómentes termékexport (Áfa tv. 98. §).",
    "NAM": "Egyéb nemzetközi ügylethez kapcsolódó adómentesség.",
    "EUFAD37": "Fordított adózás (Áfa tv. 37. §), az adót a szolgáltatás igénybevevője fizeti.",
    "EUFADE": "Fordított adózás, a teljesítés helye más tagállam.",
    "EUE": "A teljesítés helye más tagállam, nem fordított adózású ügylet.",
    "HO": "A teljesítés helye harmadik ország.",
    "ATK": "Az Áfa tv. tárgyi hatályán kívüli tétel.",
}


# ---------------------------------------------------------------- the render context


class _Context:
    """Formatted values and layout helpers handed to a template."""

    def __init__(self, rec: GeneratedRecord, spec: TemplateSpec, rng: random.Random) -> None:
        inv = rec.invoice
        self.inv = inv
        self.rng = rng
        self.number_style = rng.choice(spec.number_styles)
        self.date_style = rng.choice(spec.date_styles)
        self.decimals = 0 if inv.currency == "HUF" else 2
        self.L = {k: rng.choice(v) for k, v in LABELS.items()}
        if self.L["vat_rate"] == self.L["vat"]:  # "ÁFA | ÁFA" would be ambiguous
            self.L["vat_rate"] = "ÁFA %"
        self.cur = rng.choice(CURRENCY_TEXT[inv.currency])
        self.percent_space = rng.random() < 0.3
        self.group_iban = rng.random() < 0.5
        self.title = rng.choice(TITLES[inv.invoice_type])
        self.lines = [self._line(li) for li in inv.line_items]

    # ---- values

    def money(self, value: Decimal | None) -> str:
        return "" if value is None else format_amount(value, self.number_style, self.decimals)

    def date(self, key: str) -> str:
        d = getattr(self.inv, key)
        return "" if d is None else format_date(d, self.date_style)

    def rate(self, code: str) -> str:
        if not code.isdigit():
            return code
        return f"{code} %" if self.percent_space else f"{code}%"

    def _line(self, li: LineItem) -> dict[str, str]:
        return {
            "desc": li.description,
            "qty": format_quantity(li.quantity, self.number_style),
            "unit": li.unit or "",
            "price": self.money(li.unit_price_net),
            "rate": self.rate(li.vat_rate),
            "net": self.money(li.net_amount),
            "vat": self.money(li.vat_amount),
            "gross": self.money(li.gross_amount),
        }

    def account(self, value: str) -> str:
        if value.startswith("HU") and "-" not in value and self.group_iban:
            return " ".join(value[i : i + 4] for i in range(0, len(value), 4))
        return value

    # ---- blocks

    def party_lines(self, p: Party, label: str | None, *, split_address: bool = True) -> list[str]:
        """The party's lines; `label=None` leaves out the label line (letterhead layouts)."""
        out = [p.name] if label is None else [f"{label}:", p.name]
        if p.address:
            head, sep, tail = p.address.partition(", ")
            out += [head + sep.rstrip(), tail] if split_address and sep else [p.address]
        if p.tax_number:
            out.append(f"{self.L['tax_number']}: {p.tax_number}")
        if p.eu_vat_number:
            out.append(f"{self.L['eu_vat_number']}: {p.eu_vat_number}")
        if p.bank_account:
            out.append(f"{self.L['bank_account']}: {self.account(p.bank_account)}")
        return out

    def party(self, p: Party, label: str | None, split_address: bool = True) -> str:
        return "\n".join(self.party_lines(p, label, split_address=split_address))

    def meta_lines(self, keys: Sequence[str], kv: str = ": ") -> list[str]:
        inv = self.inv
        values = {
            "number": (self.L["invoice_number"], inv.invoice_number),
            "issue": (self.L["issue_date"], self.date("issue_date")),
            "delivery": (self.L["delivery_date"], self.date("delivery_date")),
            "due": (self.L["due_date"], self.date("due_date")),
            "payment": (
                self.L["payment_method"],
                self.rng.choice(PAYMENT_TEXT[inv.payment_method]) if inv.payment_method else "",
            ),
            "currency": (self.L["currency"], inv.currency),
        }
        return [f"{values[k][0]}{kv}{values[k][1]}" for k in keys if values[k][1]]

    def meta(self, keys: Sequence[str], kv: str = ": ", sep: str = "\n") -> str:
        return sep.join(self.meta_lines(keys, kv))

    def table(self, cols: Sequence[str], sep: str = "  ", border: str = "") -> str:
        """Item table; columns whose values are all empty are left out."""
        names = {
            "desc": "description", "qty": "quantity", "unit": "unit", "price": "unit_price",
            "rate": "vat_rate", "net": "net", "vat": "vat", "gross": "gross",
        }  # fmt: skip
        cols = [c for c in cols if any(li[c] for li in self.lines)]
        rows = [[self.L[names[c]] for c in cols]] + [[li[c] for c in cols] for li in self.lines]
        if sep in (";",):
            return "\n".join(sep.join(r) for r in rows)
        widths = [max(len(r[i]) for r in rows) for i in range(len(cols))]
        left = {"desc", "unit"}

        def fmt(r: list[str]) -> str:
            cells = [
                v.ljust(w) if c in left else v.rjust(w)
                for c, v, w in zip(cols, r, widths, strict=True)
            ]
            line = sep.join(cells)
            return f"{border}{line}{border[::-1]}" if border else line.rstrip()

        rule = "-" * len(fmt(rows[0]))
        return "\n".join([fmt(rows[0]), rule, *(fmt(r) for r in rows[1:])])

    def two_columns(self, left: Sequence[str], right: Sequence[str], gap: int = 6) -> str:
        width = max((len(s) for s in left), default=0) + gap
        n = max(len(left), len(right))
        rows = [
            (left[i] if i < len(left) else "").ljust(width) + (right[i] if i < len(right) else "")
            for i in range(n)
        ]
        return "\n".join(r.rstrip() for r in rows)

    def vat_summary(self) -> list[dict[str, str]]:
        groups: dict[str, list[LineItem]] = {}
        for li in self.inv.line_items:
            groups.setdefault(li.vat_rate, []).append(li)
        out = []
        for code, items in groups.items():
            vats = [li.vat_amount for li in items]
            vat = None if None in vats else sum((v for v in vats if v is not None), Decimal(0))
            net = sum((li.net_amount for li in items), Decimal(0))
            out.append(
                {
                    "rate": self.rate(code),
                    "net": self.money(net),
                    "vat": self.money(vat),
                    "gross": self.money(None if vat is None else net + vat),
                }
            )
        return out

    def notes(self) -> list[str]:
        return legal_notes(self.inv, self.rng, self.number_style)

    def as_dict(self) -> dict[str, Any]:
        helpers: dict[str, Callable[..., Any]] = {
            "money": self.money,
            "date": self.date,
            "party": self.party,
            "party_lines": self.party_lines,
            "meta": self.meta,
            "meta_lines": self.meta_lines,
            "table": self.table,
            "two_columns": self.two_columns,
            "vat_summary": self.vat_summary,
            "notes": self.notes,
        }
        inv = self.inv
        return {
            **helpers,
            "inv": inv,
            "L": self.L,
            "cur": self.cur,
            "title": self.title,
            "lines": self.lines,
            "seller": inv.seller,
            "buyer": inv.buyer,
            "total_net": self.money(inv.total_net),
            "total_vat": self.money(inv.total_vat),
            "total_gross": self.money(inv.total_gross),
        }


def legal_notes(inv: Invoice, rng: random.Random, number_style: str) -> list[str]:
    """Notes the law requires on this invoice: VAT exemptions, the original invoice's number
    (storno/modifying) and, on foreign-currency invoices, the VAT in HUF with the exchange rate.
    """
    out = []
    codes = dict.fromkeys(li.vat_rate for li in inv.line_items)
    out += [VAT_NOTES[c] for c in codes if c in VAT_NOTES]
    if inv.invoice_type in ("storno", "modifying"):
        out.append(f"Az eredeti számla sorszáma: {_original_number(inv, rng)}")
    if inv.currency != "HUF" and inv.total_vat != 0:
        rate = (Decimal(vocab.HUF_PER[inv.currency]) * Decimal(rng.uniform(0.95, 1.05))).quantize(
            Decimal("0.01")
        )
        huf = (inv.total_vat * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        out.append(
            f"Az áthárított adó forintban: {format_amount(huf, number_style, 0)} Ft "
            f"(MNB árfolyam: 1 {inv.currency} = {format_amount(rate, number_style, 2)} Ft)"
        )
    return out


def _original_number(inv: Invoice, rng: random.Random) -> str:
    """An earlier invoice number in the same series (never the invoice's own).

    Only the sequence part changes; a year written into the number stays a year. The first
    invoice of a year points to one late in the previous year.
    """
    number = inv.invoice_number
    matches = list(re.finditer(r"\d+", number))
    if not matches:
        return f"{number}-0"
    m = matches[-1]
    run, year = m.group(), str(inv.issue_date.year)
    # "{prefix}{year}{n:05d}" writes year and sequence as one run of digits.
    year_in_run = len(run) > len(year) and run.startswith(year)
    head, seq = (run[: len(year)], run[len(year) :]) if year_in_run else ("", run)
    n = int(seq)
    if n > 1:
        earlier = n - rng.randint(1, min(n - 1, 200))
        return number[: m.start()] + head + str(earlier).zfill(len(seq)) + number[m.end() :]
    previous = str(inv.issue_date.year - 1)
    late = str(rng.randint(min(500, 10 ** len(seq) - 1), 10 ** len(seq) - 1)).zfill(len(seq))
    if year_in_run:
        return number[: m.start()] + previous + late + number[m.end() :]
    prefix = number[: m.start()]
    at = prefix.rfind(year)
    if at != -1:
        prefix = prefix[:at] + previous + prefix[at + len(year) :]
    return prefix + late + number[m.end() :]


# ---------------------------------------------------------------- entry points

_ENV = jinja2.Environment(
    loader=jinja2.FileSystemLoader(TEMPLATE_DIR),
    undefined=jinja2.StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
    autoescape=False,  # plain text output, never HTML
)


def render(record: GeneratedRecord, template_id: str, variant: int = 0) -> Rendered:
    spec = TEMPLATES_BY_ID[template_id]
    rng = random.Random(f"{record.record_id}:{template_id}:{variant}")
    ctx = _Context(record, spec, rng)
    text = _ENV.get_template(f"{template_id}.j2").render(ctx.as_dict())
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    return Rendered(
        record_id=record.record_id,
        template_id=template_id,
        family=spec.family,
        number_style=ctx.number_style,
        date_style=ctx.date_style,
        text=text,
    )
