"""Free-form invoice texts written by the render teacher (SPEC §5.2).

The teacher gets the record's values, already formatted in a Hungarian style chosen here, plus a
writing style (an email that carries the invoice, or a freelancer's plain-text invoice) and a
layout hint. Its text is kept only if `check_render` finds no problem:

- every non-null value is readable in it (value_presence.missing_values);
- it adds no identifier or date the record doesn't have: a gold label of null must not sit next
  to an invented tax number or due date;
- it is complete (not cut off by max_tokens) and is plain Hungarian text, not Markdown, JSON or
  the prompt's English data keys.
"""

import random
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from hu_invoice.generator.formatting import MONTHS, format_amount, format_date, format_quantity
from hu_invoice.generator.records import GeneratedRecord
from hu_invoice.generator.render import PAYMENT_TEXT, legal_notes
from hu_invoice.normalize import parse_hu_date
from hu_invoice.schema import Invoice, LineItem, Party
from hu_invoice.teacher import Message
from hu_invoice.value_presence import missing_values

PROMPT_VERSION = "render-v3"
STYLES = ("email", "freelancer")
_NUMBER_STYLES = ("space_comma", "dot_comma", "plain_comma")
_DATE_STYLES = ("dotted", "spaced", "long")

_STYLE_TASKS = {
    "email": (
        "Write the body of a Hungarian business email in which the seller sends this invoice to "
        "the buyer. The invoice itself is pasted into the email body in plain text, after a short "
        "greeting, and the email ends with a short closing signed with the seller's name."
    ),
    "freelancer": (
        "Write this invoice in Hungarian as a freelancer or small business would type it in a "
        "word processor or a plain-text editor: a simple, tidy invoice document."
    ),
}
_LAYOUT_HINTS = (
    "List the line items as numbered lines.",
    "Put the line items in a simple text table aligned with spaces.",
    "Give each line item its own short paragraph.",
    "List the line items as lines starting with a dash.",
)
_TONES = ("formal", "friendly but professional", "brief and matter-of-fact")
_TYPE_TEXT = {
    "normal": "normál számla",
    "storno": "sztornó (érvénytelenítő) számla",
    "modifying": "módosító (helyesbítő) számla",
    "advance": "előlegszámla",
}
_PAYMENT = {
    "bank_transfer": ("átutalás", "banki átutalás"),
    "cash": ("készpénz",),
    "card": ("bankkártya",),
    "other": PAYMENT_TEXT["other"],
}
_SYSTEM = (
    "You write realistic Hungarian business documents. Output only the requested text: no "
    "explanations, no Markdown formatting, no code blocks."
)

# Identifier- and date-shaped strings, to catch values the teacher made up.
_IDENTIFIER_PATTERNS = (
    re.compile(r"(?<![0-9])[0-9]{8}-[0-9]-[0-9]{2}(?![0-9])"),  # tax number
    re.compile(r"(?<![0-9])[0-9]{8}[ -][0-9]{8}(?:[ -][0-9]{8})?(?![0-9])"),  # HU bank account
    re.compile(r"\b[A-Z]{2}[0-9]{2}(?: ?[0-9A-Z]{4}){2,7}(?: ?[0-9A-Z]{1,4})?\b"),  # IBAN
    re.compile(r"\b[A-Z]{2}[0-9A-Z]{8,12}\b"),  # EU VAT number
)
_NUMERIC_DATE = re.compile(r"(?<![0-9])[0-9]{4} ?[./-] ?[0-9]{1,2} ?[./-] ?[0-9]{1,2}\.?(?![0-9])")
_NAMED_DATE = re.compile(
    r"(?<![0-9])[0-9]{4}\.? ?(?:" + "|".join(MONTHS) + r")\w*\.? ?[0-9]{1,2}\.?(?![0-9])",
    re.IGNORECASE,
)
_SCHEMA_KEYS = ("invoice_number", "line_items", "unit_price_net", "total_gross", "vat_rate")
# English keys of the prompt's data block; any of them in the text means the teacher copied it.
_ENGLISH_KEYS = re.compile(
    r"\b(?:invoice (?:number|type)|issue date|due date|payment method|seller|buyer|unit price|"
    r"required note|totals?|quantity|gross|VAT amount)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RenderRequest:
    record_id: str
    attempt: int
    style: str
    number_style: str
    date_style: str
    notes: tuple[str, ...]
    messages: tuple[Message, ...]


def _compact(s: str) -> str:
    return re.sub(r"[\s./-]", "", s).upper()


def _party_facts(role: str, p: Party) -> list[str]:
    out = [f"{role} name: {p.name}"]
    for key, name in (
        ("address", "address"),
        ("tax_number", "Hungarian tax number"),
        ("eu_vat_number", "EU VAT number"),
        ("bank_account", "bank account"),
    ):
        value = getattr(p, key)
        if value is not None:
            out.append(f"{role} {name}: {value}")
    return out


def _item_facts(i: int, li: LineItem, money: dict[str, str], number_style: str) -> str:
    rate = f"{li.vat_rate}%" if li.vat_rate.isdigit() else li.vat_rate
    qty = format_quantity(li.quantity, number_style)
    parts = [
        f"item {i}: {li.description}",
        f"quantity {qty}" + (f" {li.unit}" if li.unit else ""),
        f"net unit price {money['unit_price_net']}",
        f"VAT {rate}",
        f"net {money['net_amount']}",
    ]
    if li.vat_amount is not None:
        parts.append(f"VAT amount {money['vat_amount']}")
    if li.gross_amount is not None:
        parts.append(f"gross {money['gross_amount']}")
    return "; ".join(parts)


def invoice_facts(
    inv: Invoice, rng: random.Random, number_style: str, date_style: str, notes: Sequence[str]
) -> str:
    """The record as English-keyed lines with Hungarian-formatted values.

    The keys are English on purpose: the teacher has to choose the Hungarian wording itself,
    instead of copying a ready-made Hungarian layout (render-v1 did, and its texts looked like
    one more template).
    """
    decimals = 0 if inv.currency == "HUF" else 2

    def money(value: Decimal) -> str:
        return format_amount(value, number_style, decimals)

    lines = [
        f"invoice number: {inv.invoice_number}",
        f"invoice type: {_TYPE_TEXT[inv.invoice_type]}",
    ]
    for key, label in (
        ("issue_date", "issue date"),
        ("delivery_date", "delivery (fulfilment) date"),
        ("due_date", "payment due date"),
    ):
        d = getattr(inv, key)
        if d is not None:
            lines.append(f"{label}: {format_date(d, date_style)}")
    if inv.payment_method is not None:
        lines.append(f"payment method: {rng.choice(_PAYMENT[inv.payment_method])}")
    lines.append(f"currency: {inv.currency}")
    lines += _party_facts("seller", inv.seller) + _party_facts("buyer", inv.buyer)
    for i, li in enumerate(inv.line_items, 1):
        amounts = {
            k: money(getattr(li, k))
            for k in ("unit_price_net", "net_amount", "vat_amount", "gross_amount")
            if getattr(li, k) is not None
        }
        lines.append(_item_facts(i, li, amounts, number_style))
    lines.append(
        f"totals: net {money(inv.total_net)}; VAT {money(inv.total_vat)}; "
        f"gross (amount payable) {money(inv.total_gross)}"
    )
    lines += [f"required note: {n}" for n in notes]
    return "\n".join(lines)


def _rules(inv: Invoice) -> list[str]:
    rules = [
        "Write the whole document in Hungarian. The data below has English keys: never copy "
        "them, and do not copy the data's layout either. Use the Hungarian labels and layout a "
        "real invoice of this kind would use, in your own words.",
        "Include every value, written exactly as given (same digits, signs, decimal commas and "
        "date format). Names, item descriptions, units and VAT codes stay as given, too.",
        "Keep every minus sign: negative amounts stay negative.",
        "Do not add any data that is not listed: no other dates, tax numbers, bank account "
        "numbers, amounts, people, phone numbers, e-mail addresses or web addresses.",
        "Introduce the seller with a word like Eladó, Szállító or Kiállító, and the buyer with "
        "Vevő or Megrendelő.",
        "Include every line item with its quantity, unit, unit price, VAT rate and amounts.",
        "Copy each required note word for word.",
    ]
    if inv.payment_method is not None:
        rules.append("Write the payment method after the label 'Fizetési mód:'.")
    else:  # render-v2 asked for the label anyway and got an empty "Fizetési mód:" line
        rules.append("The payment method is unknown: do not mention it.")
    if inv.invoice_type == "normal":
        rules.append(
            "This is a normal invoice: never use the words sztornó, storno, érvénytelenítő, "
            "módosító, helyesbítő or előleg, and do not call it a 'normál számla', just a számla."
        )
    else:
        rules.append(f"The title must say that this is a {_TYPE_TEXT[inv.invoice_type]}.")
    return rules


def build_request(record: GeneratedRecord, seed: int, attempt: int = 0) -> RenderRequest:
    """Deterministic in (seed, record id, attempt); a new attempt asks for a different text."""
    rng = random.Random(f"{seed}:{record.record_id}:{attempt}")
    inv = record.invoice
    style = rng.choice(STYLES)
    number_style = rng.choice(_NUMBER_STYLES)
    date_style = rng.choice(_DATE_STYLES)
    notes = tuple(legal_notes(inv, rng, number_style))
    facts = invoice_facts(inv, rng, number_style, date_style, notes)
    rules = "\n".join(f"{i}. {r}" for i, r in enumerate(_rules(inv), 1))
    user = (
        f"{_STYLE_TASKS[style]}\nTone: {rng.choice(_TONES)}. {rng.choice(_LAYOUT_HINTS)}\n\n"
        f"Rules:\n{rules}\n\nInvoice data:\n{facts}\n"
    )
    messages: tuple[Message, ...] = (
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": user},
    )
    return RenderRequest(
        record_id=record.record_id,
        attempt=attempt,
        style=style,
        number_style=number_style,
        date_style=date_style,
        notes=notes,
        messages=messages,
    )


def clean_text(text: str) -> str:
    """Strip the Markdown a chat model adds even when told not to (fences, bold)."""
    text = re.sub(r"^```[a-z]*\s*$", "", text, flags=re.MULTILINE)
    text = text.replace("**", "")
    text = drop_normal_type_line(text)
    return text.strip() + "\n"


def _known_identifiers(inv: Invoice, notes: Sequence[str]) -> list[str]:
    values = [inv.invoice_number, *notes]
    for p in (inv.seller, inv.buyer):
        values += [v for v in (p.tax_number, p.eu_vat_number, p.bank_account) if v is not None]
    return [_compact(v) for v in values]


def _dates_in(text: str) -> list[str]:
    return [m.group() for m in (*_NUMERIC_DATE.finditer(text), *_NAMED_DATE.finditer(text))]


def invented_values(inv: Invoice, text: str, notes: Sequence[str] = ()) -> list[str]:
    """Identifier- or date-shaped strings in `text` that the record does not contain."""
    known = _known_identifiers(inv, notes)
    found: list[str] = []
    for pattern in _IDENTIFIER_PATTERNS:
        for m in pattern.finditer(text):
            value = _compact(m.group())
            if sum(c.isdigit() for c in value) >= 6 and not any(value in k for k in known):
                found.append(m.group())
    dates = {d for d in (inv.issue_date, inv.delivery_date, inv.due_date) if d is not None}
    for s in _dates_in(text):
        try:
            d: date | None = parse_hu_date(s)
        except ValueError:
            d = None
        if d not in dates:
            found.append(s)
    return list(dict.fromkeys(found))


_LABEL_STEMS = {
    "tax_number": ("adó",),
    "eu_vat_number": ("közösségi", "eu", "vat", "áfa", "adó"),
    "bank_account": ("számla", "szla", "iban"),
    "currency": ("pénznem", "valuta", "deviza"),
    "issue_date": ("kelt", "kiállít", "kibocsát", "dátum"),
    "delivery_date": ("teljesít", "szállít"),
    "due_date": ("határidő", "esedék", "fizet"),
}
_DATE_FIELDS = ("issue_date", "delivery_date", "due_date")
_ROLE_STEMS = {
    "seller": ("eladó", "szállító", "kiállító", "értékesítő", "számlakibocsátó"),
    "buyer": ("vevő", "megrendelő", "vásárló"),
}
# The label right before a value: the text after the last separator, up to a colon.
_LABEL_BEFORE = re.compile(r"([^\n|;:,]*):[ \t]*$")


def _label_before(text: str, start: int) -> str | None:
    line_start = text.rfind("\n", 0, start) + 1
    m = _LABEL_BEFORE.search(text[line_start:start])
    if m is None:
        return None
    label = re.split(f" [-{chr(0x2013)}] ", m.group(1))[-1]  # hyphen or en dash between pairs
    return label.strip().lower()


def _flexible(value: str) -> re.Pattern[str]:
    """Match an identifier written with or without spaces/hyphens between its characters."""
    chars = [re.escape(c) for c in value if c.isalnum()]
    return re.compile(r"(?<![0-9A-Za-z])" + r"[ -]?".join(chars) + r"(?![0-9A-Za-z])")


def _date_spans(text: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group()) for p in (_NUMERIC_DATE, _NAMED_DATE) for m in p.finditer(text)]


def mislabeled_values(inv: Invoice, text: str) -> list[str]:
    """Fields whose value directly follows a label naming something else.

    Only "Label: value" pairs are checked (table cells have no label of their own). Caught:
    an identifier under the wrong kind of label ("Bankkártya: <account>") or the other party's
    role ("Eladó adószáma: <buyer's tax number>"), a currency code not under a currency label
    ("Áfa: HUF"), and a date under another date's label (when the two dates differ).
    """
    found: list[str] = []

    def judge(field: str, start: int, role: str | None = None) -> None:
        label = _label_before(text, start)
        if label is None:
            return
        own = _LABEL_STEMS[field.rsplit(".", 1)[-1]]
        wrong = not any(s in label for s in own)
        if field.endswith("bank_account") and label == "bank":  # "Bank: 1177...", a real form
            wrong = False
        if role is not None:
            other = "buyer" if role == "seller" else "seller"
            wrong |= any(s in label for s in _ROLE_STEMS[other])
        if field in _DATE_FIELDS:
            others = (f for f in _DATE_FIELDS if f != field)
            wrong |= any(s in label for f in others for s in _LABEL_STEMS[f] if s != "dátum")
        if wrong:
            found.append(field)

    for role, party in (("seller", inv.seller), ("buyer", inv.buyer)):
        for key in ("tax_number", "eu_vat_number", "bank_account"):
            value = getattr(party, key)
            if value is not None:
                for m in _flexible(value).finditer(text):
                    judge(f"{role}.{key}", m.start(), role)
    for m in re.finditer(rf"(?<![A-Za-z]){inv.currency}(?![A-Za-z])", text):
        judge("currency", m.start())
    dates = [(f, getattr(inv, f)) for f in _DATE_FIELDS if getattr(inv, f) is not None]
    unique = {d: f for f, d in dates if sum(d == other for _, other in dates) == 1}
    for start, s in _date_spans(text):
        try:
            field = unique.get(parse_hu_date(s))
        except ValueError:
            continue
        if field is not None:
            judge(field, start)
    return list(dict.fromkeys(found))


_NORMAL_TYPE_LINE = re.compile(
    r"^[ \t]*[-•*]?[ \t]*számla[ \t]*típus(?:a)?[ \t]*:[ \t]*normál(?: számla)?[ \t]*\n?",
    re.IGNORECASE | re.MULTILINE,
)


def drop_normal_type_line(text: str) -> str:
    """Remove "Számla típusa: normál számla": no real invoice says so; the prompt did."""
    return _NORMAL_TYPE_LINE.sub("", text)


def check_render(
    inv: Invoice, text: str, notes: Sequence[str] = (), finish_reason: str | None = "stop"
) -> list[str]:
    """Why a teacher render must be discarded; empty means keep it."""
    reasons: list[str] = []
    if finish_reason == "length":
        reasons.append("truncated")
    if not text.strip():
        return [*reasons, "empty"]
    if any(k in text for k in _SCHEMA_KEYS) or text.lstrip().startswith("{"):
        reasons.append("json")
    if re.search(r"^#{1,6} ", text, flags=re.MULTILINE):
        reasons.append("markdown")
    if _ENGLISH_KEYS.search(text):
        reasons.append("english")
    reasons += [f"missing:{p}" for p in missing_values(inv, text)]
    reasons += [f"invented:{v}" for v in invented_values(inv, text, notes)]
    reasons += [f"mislabeled:{f}" for f in mislabeled_values(inv, text)]
    return reasons
