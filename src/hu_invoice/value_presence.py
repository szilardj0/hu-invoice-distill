"""Check that every non-null label value is readable in an invoice text (SPEC §5.2).

Used to verify template renders and to discard teacher-written renders that drop or alter a
value. Matching is lenient about formatting (number/date styles, case, whitespace, separators)
and strict about values: "38 100" is not found inside "138 100".
"""

import re
import unicodedata
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from hu_invoice.generator.formatting import (
    DATE_STYLES,
    MONTHS,
    NUMBER_STYLES,
    format_amount,
    format_date,
)
from hu_invoice.normalize import normalize_text
from hu_invoice.schema import Invoice, Party

_SPACE_VARIANTS = re.compile("[\u00a0\u202f\u2009]")
_SEPARATORS = re.compile(r"[\s\-]")

# A number must not continue into digits, a decimal part, or another 3-digit group:
# "38 100" is not found in "138 100", "38 1000", "38 100,5" or "1 238 100".

_MONTH_ABBREVIATIONS = (
    "jan.", "febr.", "márc.", "ápr.", "máj.", "jún.",
    "júl.", "aug.", "szept.", "okt.", "nov.", "dec.",
)  # fmt: skip

_INVOICE_TYPE_WORDS = {
    "storno": ("sztornó", "storno", "érvénytelenítő"),
    "modifying": ("módosító", "helyesbítő"),
    "advance": ("előleg",),
}
_PAYMENT_WORDS = {
    "bank_transfer": ("átutalás", "utalás"),
    "cash": ("készpénz",),
    "card": ("kártya",),
    "other": ("egyéb", "utánvét", "kompenzáció", "csekk"),
}
_CURRENCY_WORDS = {
    "HUF": ("huf", "ft", "forint"),
    "EUR": ("eur", "€", "euró", "euro"),
    "USD": ("usd", "$", "dollár", "dollar"),
}
_VAT_PHRASES = {
    "AAM": ("alanyi adómentes",),
    "TAM": ("tárgyi adómentes",),
    "FAD": ("fordított adózás",),
    "KBAET": ("közösségen belüli",),
}


def _prepare(text: str) -> str:
    return normalize_text(_SPACE_VARIANTS.sub(" ", text))


def _has_word(text: str, word: str) -> bool:
    w = re.escape(normalize_text(word))
    return re.search(rf"(?<!\w){w}(?!\w)", text) is not None


def _number_forms(value: Decimal) -> set[str]:
    v = abs(value)
    forms = set()
    for decimals in range(4):
        if v != v.quantize(Decimal(1).scaleb(-decimals)):
            continue
        forms |= {format_amount(v, style, decimals) for style in NUMBER_STYLES}
    return forms


def _bounded_at(text: str, i: int, j: int) -> bool:
    """True if text[i:j] is a whole number, not part of a longer one."""
    before, after = text[max(0, i - 2) : i], text[j : j + 5]
    if before[-1:].isdigit() or (len(before) == 2 and before[0].isdigit() and before[1] in "., "):
        return False
    if after[:1].isdigit() or (after[:1] in ".," and after[1:2].isdigit()):
        return False
    return not (
        after[:1] == " "
        and after[1:4].isdigit()
        and len(after[1:4]) == 3
        and not after[4:5].isdigit()
    )


def _has_number(text: str, value: Decimal) -> bool:
    for form in _number_forms(value):
        i = text.find(form)
        while i != -1:
            if _bounded_at(text, i, i + len(form)):
                return True
            i = text.find(form, i + 1)
    return False


def _date_forms(d: date) -> set[str]:
    forms = {format_date(d, style) for style in DATE_STYLES}
    forms |= {
        f"{d.year}.{d.month}.{d.day}.",
        f"{d.year}. {d.month}. {d.day}.",
        f"{d.year}. {_MONTH_ABBREVIATIONS[d.month - 1]} {d.day}.",
        f"{d.year}. {MONTHS[d.month - 1]} {d.day:02d}.",
    }
    # Also accept each form without its final dot.
    forms |= {f.rstrip(".") for f in forms}
    return {normalize_text(f) for f in forms}


def _has_date(text: str, d: date) -> bool:
    return any(
        form in text and re.search(rf"(?<!\d){re.escape(form)}(?!\d)", text) is not None
        for form in _date_forms(d)
    )


def _has_identifier(text: str, compact_text: str, value: str) -> bool:
    if _has_word(text, value):
        return True
    return _SEPARATORS.sub("", normalize_text(value)) in compact_text


def _party_values(party: Party, prefix: str) -> Iterator[tuple[str, str, str]]:
    yield f"{prefix}.name", "text", party.name
    for key in ("tax_number", "eu_vat_number", "bank_account"):
        value = getattr(party, key)
        if value is not None:
            yield f"{prefix}.{key}", "identifier", value
    if party.address is not None:
        yield f"{prefix}.address", "text", party.address


def missing_values(inv: Invoice, text: str) -> list[str]:
    """Paths of non-null fields whose value can't be found in `text`."""
    t = _prepare(text)
    compact = _SEPARATORS.sub("", t)
    # Numbers are matched where whitespace is not collapsed: in "30 000   8 100" the wide gap is
    # a column break, while a single space may be a thousands separator.
    spaced = unicodedata.normalize("NFC", _SPACE_VARIANTS.sub(" ", text))
    missing: list[str] = []

    def need(path: str, found: bool) -> None:
        if not found:
            missing.append(path)

    need("invoice_number", _has_identifier(t, compact, inv.invoice_number))
    if inv.invoice_type in _INVOICE_TYPE_WORDS:
        need("invoice_type", any(w in t for w in _INVOICE_TYPE_WORDS[inv.invoice_type]))
    for key in ("issue_date", "delivery_date", "due_date"):
        d = getattr(inv, key)
        if d is not None:
            need(key, _has_date(t, d))
    if inv.payment_method is not None:
        need("payment_method", any(w in t for w in _PAYMENT_WORDS[inv.payment_method]))
    need("currency", any(_has_word(t, w) for w in _CURRENCY_WORDS[inv.currency]))

    for path, kind, value in [
        *_party_values(inv.seller, "seller"),
        *_party_values(inv.buyer, "buyer"),
    ]:
        if kind == "identifier":
            need(path, _has_identifier(t, compact, value))
        else:
            need(path, normalize_text(value) in t)

    for i, li in enumerate(inv.line_items):
        p = f"line_items[{i}]"
        need(f"{p}.description", normalize_text(li.description) in t)
        if li.unit is not None:
            need(f"{p}.unit", _has_word(t, li.unit))
        if li.vat_rate.isdigit():
            rate_found = re.search(rf"(?<!\d){li.vat_rate}\s?%", t) is not None
        else:
            words = (li.vat_rate, *_VAT_PHRASES.get(li.vat_rate, ()))
            rate_found = any(_has_word(t, w) for w in words)
        need(f"{p}.vat_rate", rate_found)
        for key in ("quantity", "unit_price_net", "net_amount", "vat_amount", "gross_amount"):
            amount = getattr(li, key)
            if amount is not None:
                need(f"{p}.{key}", _has_number(spaced, amount))

    for key in ("total_net", "total_vat", "total_gross"):
        need(key, _has_number(spaced, getattr(inv, key)))
    return missing
