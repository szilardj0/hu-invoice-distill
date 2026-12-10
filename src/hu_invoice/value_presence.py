"""Check that every non-null label value is readable in an invoice text (SPEC §5.2).

Used to verify template renders and to discard teacher-written renders that drop or alter a
value. Matching is lenient about formatting (number/date styles, case, whitespace, separators)
and strict about values:

- numbers and words must stand alone: "38 100" is not found in "138 100", "Nagy Anna" not in
  "Nagy Annamária";
- a negative amount needs its minus sign (or parentheses), a positive one must not have one;
- a value needed by n fields must occur n times, so equal values (issue and delivery date on
  the same day, net == gross on a 0 % line) can't all be satisfied by one occurrence;
- a party's name must not be introduced by the other party's role label ("Vevő: <seller>").

Passing is necessary, not sufficient: it does not prove each value sits next to its own label.
"""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Hashable, Iterator
from datetime import date
from decimal import Decimal
from functools import lru_cache

from hu_invoice.generator.formatting import (
    DATE_STYLES,
    MONTHS,
    NUMBER_STYLES,
    format_amount,
    format_date,
)
from hu_invoice.normalize import normalize_text
from hu_invoice.schema import Invoice, Party

# Whitespace other than space, tab and newline (no-break and thin spaces, CR, ...) -> space.
_ODD_SPACES = re.compile(r"[^\S \t\n]")
_SEPARATORS = re.compile(r"[\s\-]")
# _SEPARATORS as a set, for text already through normalize_text (all whitespace is a space).
_SEPARATOR_CHARS = frozenset(" -")
_MINUS_SIGNS = "-" + chr(0x2212)

_MONTH_ABBREVIATIONS = (
    "jan.", "febr.", "márc.", "ápr.", "máj.", "jún.",
    "júl.", "aug.", "szept.", "okt.", "nov.", "dec.",
)  # fmt: skip

_INVOICE_TYPE_WORDS = {
    "storno": ("sztornó", "storno", "érvénytelenítő"),
    "modifying": ("módosító", "helyesbítő"),
    "advance": ("előleg",),
}
# Matched as word prefixes, so Hungarian suffixes are fine ("átutalással", "kártyával").
_PAYMENT_WORDS = {
    "bank_transfer": ("átutalás", "utalás"),
    "cash": ("készpénz",),
    "card": ("kártya", "kártyá", "bankkártya", "bankkártyá"),
    "other": ("egyéb", "utánvét", "kompenzáció", "csekk"),
}
# The payment word must follow a payment label, so e.g. the NAM note "Egyéb nemzetközi ..."
# does not count as payment method "other".
_PAYMENT_LABEL = r"fizet(?:ési|és)?\s*(?:mód(?:ja)?)?\s*[:;|]?\s*(?:\w+\s+)?"
# A table column headed "Fizetési mód": layout text keeps the column's start, so the payment
# word is in the cell below that starts where the header does.
_PAYMENT_HEADER = re.compile(r"fizetési\s+mód(?:ja)?")
_CELL = re.compile(r"\S+(?: \S+)*")  # text runs; two or more spaces part cells
_COLUMN_SLACK = 2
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
_ROLE_WORDS = {
    "seller": ("eladó", "elado", "szállító", "kiállító", "számlakibocsátó", "értékesítő"),
    "buyer": ("vevő", "vevo", "megrendelő", "vásárló"),
}


def _prepare(text: str) -> str:
    return normalize_text(_ODD_SPACES.sub(" ", text))


def _is_word_char(c: str) -> bool:
    return c.isalnum() or c == "_"


def _word_positions(text: str, word: str) -> list[int]:
    """Start positions of `word` (normalized) not glued to letters/digits on either side.

    Plain string search instead of a regex per value: names and descriptions are nearly all
    unique, and compiling a pattern for each dominated the run time.
    """
    w = normalize_text(word)
    out: list[int] = []
    i = text.find(w) if w else -1
    while i != -1:
        j = i + len(w)
        # A letter or digit right next to the match glues it to a longer word ("Bt.x" too).
        glued_before = i > 0 and _is_word_char(text[i - 1]) and _is_word_char(w[0])
        glued_after = j < len(text) and _is_word_char(text[j])
        if not (glued_before or glued_after):
            out.append(i)
        i = text.find(w, i + 1)
    return out


def _count_word(text: str, word: str) -> int:
    return len(_word_positions(text, word))


def _has_word(text: str, word: str) -> bool:
    return bool(_word_positions(text, word))


# ---------------------------------------------------------------- numbers


@lru_cache(maxsize=1 << 16)
def _number_forms(value: Decimal) -> frozenset[str]:
    v = abs(value)
    forms = set()
    for decimals in range(4):
        if v != v.quantize(Decimal(1).scaleb(-decimals)):
            continue
        forms |= {format_amount(v, style, decimals) for style in NUMBER_STYLES}
    return frozenset(forms)


def _bounded_at(text: str, i: int, j: int) -> bool:
    """True if text[i:j] is a whole number, not part of a longer one."""
    before, after = text[max(0, i - 2) : i], text[j : j + 5]
    if before[-1:].isdigit():
        return False
    if len(before) == 2 and before[0].isdigit() and before[1] in "., ":
        # "37 195200" is two numbers: a thousands group after "37 " has exactly 3 digits.
        # After a comma or dot it may be a fraction ("37,195200", "37.195200"): rejected.
        lead = len(text[i:j]) - len(text[i:j].lstrip("0123456789"))
        if before[1] in ".," or lead == 3:
            return False
    if after[:1].isdigit() or (after[:1] in ".," and after[1:2].isdigit()):
        return False
    return not (
        after[:1] == " "
        and after[1:4].isdigit()
        and len(after[1:4]) == 3
        and not after[4:5].isdigit()
    )


def _negative_at(text: str, i: int, j: int) -> bool:
    """A minus sign right before (not a hyphen inside a word), or accounting parentheses."""
    if i >= 1 and text[i - 1] in _MINUS_SIGNS and not (i >= 2 and text[i - 2].isalnum()):
        return True
    return i >= 1 and text[i - 1] == "(" and text[j : j + 1] == ")"


def _number_positions(text: str, value: Decimal) -> set[int]:
    out = set()
    for form in _number_forms(value):
        i = text.find(form)
        while i != -1:
            j = i + len(form)
            if _bounded_at(text, i, j) and _negative_at(text, i, j) == (value < 0):
                out.add(i)
            i = text.find(form, i + 1)
    return out


# ---------------------------------------------------------------- dates


@lru_cache(maxsize=1 << 12)
def _date_forms(d: date) -> frozenset[str]:
    forms = {format_date(d, style) for style in DATE_STYLES}
    forms |= {
        f"{d.year}.{d.month}.{d.day}.",
        f"{d.year}. {d.month}. {d.day}.",
        f"{d.year}. {_MONTH_ABBREVIATIONS[d.month - 1]} {d.day}.",
        f"{d.year}. {MONTHS[d.month - 1]} {d.day:02d}.",
    }
    # Also accept each form without its final dot.
    forms |= {f.rstrip(".") for f in forms}
    return frozenset(normalize_text(f) for f in forms)


def _date_positions(text: str, d: date) -> set[int]:
    out = set()
    for form in _date_forms(d):
        if form in text:
            out |= {m.start() for m in re.finditer(rf"(?<!\d){re.escape(form)}(?!\d)", text)}
    return out


# ---------------------------------------------------------------- identifiers and roles


class _Compact:
    """The text without spaces and hyphens, mapped back to positions in the original."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.index = [i for i, c in enumerate(text) if c not in _SEPARATOR_CHARS]
        self.compact = "".join(text[i] for i in self.index)

    def has(self, value: str) -> bool:
        """Whole identifier, ignoring spaces and hyphens inside it ("HU28 1177 ...")."""
        core = _SEPARATORS.sub("", normalize_text(value))
        k = self.compact.find(core) if core else -1
        while k != -1:
            start, end = self.index[k], self.index[k + len(core) - 1] + 1
            glued_before = start > 0 and _is_word_char(self.text[start - 1])
            glued_after = end < len(self.text) and _is_word_char(self.text[end])
            if not (glued_before and _is_word_char(core[0])) and not (
                glued_after and _is_word_char(core[-1])
            ):
                return True
            k = self.compact.find(core, k + 1)
        return False


_ROLE_LABELS = {
    role: re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, words))})[\w ]{{0,12}}?\s*[:;|]?")
    for role, words in _ROLE_WORDS.items()
}
# The same label, ending right where a name starts.
_ROLE_PREFIXES = {role: re.compile(p.pattern + r"\s*$") for role, p in _ROLE_LABELS.items()}


def _introduced_by_other_role(lines: list[str], name: str, other_role: str) -> bool:
    """True if `name` follows the other party's role label: "Vevő: <seller name>"."""
    label = _ROLE_LABELS[other_role]
    for k, line in enumerate(lines):
        for p in _word_positions(line, name):
            if _ROLE_PREFIXES[other_role].search(line[:p]):
                return True  # "Vevő: <name>" on one line
        if label.fullmatch(line):  # "Vevő:" alone, "<name>" on the next non-empty line
            nxt = next((s for s in lines[k + 1 :] if s), "")
            if 0 in _word_positions(nxt, name):
                return True
    return False


def _payment_in_column(text: str, words: str) -> bool:
    """True if a "Fizetési mód" column header has the payment word (an alternation of
    `words`) in the first cell below it that starts in the same column."""
    lines = unicodedata.normalize("NFC", _ODD_SPACES.sub(" ", text)).lower().splitlines()
    for k, line in enumerate(lines):
        for m in _PAYMENT_HEADER.finditer(line):
            for below in lines[k + 1 : k + 4]:
                cells = [
                    c for c in _CELL.finditer(below) if abs(c.start() - m.start()) <= _COLUMN_SLACK
                ]
                if cells:
                    if re.search(rf"(?<!\w)(?:{words})", cells[0].group()):
                        return True
                    break
    return False


def _party_values(party: Party, prefix: str) -> Iterator[tuple[str, str, str]]:
    yield f"{prefix}.name", "text", party.name
    for key in ("tax_number", "eu_vat_number", "bank_account"):
        value = getattr(party, key)
        if value is not None:
            yield f"{prefix}.{key}", "identifier", value
    if party.address is not None:
        yield f"{prefix}.address", "text", party.address


# ---------------------------------------------------------------- the check


def missing_values(inv: Invoice, text: str) -> list[str]:
    """Paths of non-null fields whose value can't be found in `text` (see module doc)."""
    t = _prepare(text)
    compact = _Compact(t)
    lines = [normalize_text(s) for s in _ODD_SPACES.sub(" ", text).splitlines()]
    # Numbers are matched where whitespace is not collapsed: in "30 000   8 100" the wide gap is
    # a column break, while a single space may be a thousands separator.
    spaced = unicodedata.normalize("NFC", _ODD_SPACES.sub(" ", text))
    missing: list[str] = []

    def need(path: str, found: bool) -> None:
        if not found:
            missing.append(path)

    # Values several fields may share: each group must occur at least once per field.
    groups: dict[tuple[str, Hashable], list[str]] = defaultdict(list)

    need("invoice_number", compact.has(inv.invoice_number))
    if inv.invoice_type in _INVOICE_TYPE_WORDS:
        need("invoice_type", any(w in t for w in _INVOICE_TYPE_WORDS[inv.invoice_type]))
    else:  # a normal invoice must not call itself storno, modifying or advance
        other_words = [w for words in _INVOICE_TYPE_WORDS.values() for w in words]
        need("invoice_type", not any(w in t for w in other_words))
    for key in ("issue_date", "delivery_date", "due_date"):
        d = getattr(inv, key)
        if d is not None:
            groups[("date", d)].append(key)
    if inv.payment_method is not None:
        words = "|".join(re.escape(w) for w in _PAYMENT_WORDS[inv.payment_method])
        labelled = re.search(rf"{_PAYMENT_LABEL}(?<!\w)(?:{words})", t) is not None
        need("payment_method", labelled or _payment_in_column(text, words))
    need("currency", any(_has_word(t, w) for w in _CURRENCY_WORDS[inv.currency]))

    for prefix, party, other in (("seller", inv.seller, "buyer"), ("buyer", inv.buyer, "seller")):
        for path, kind, value in _party_values(party, prefix):
            if kind == "identifier":
                need(path, compact.has(value))
            else:
                need(path, _has_word(t, value))
        if _introduced_by_other_role(lines, party.name, other):
            missing.append(f"{prefix}.name")

    for i, li in enumerate(inv.line_items):
        p = f"line_items[{i}]"
        need(f"{p}.description", _has_word(t, li.description))
        if li.unit is not None:
            groups[("unit", li.unit)].append(f"{p}.unit")
        groups[("rate", li.vat_rate)].append(f"{p}.vat_rate")
        for key in ("quantity", "unit_price_net", "net_amount", "vat_amount", "gross_amount"):
            amount = getattr(li, key)
            if amount is not None:
                groups[("number", amount)].append(f"{p}.{key}")
    for key in ("total_net", "total_vat", "total_gross"):
        groups[("number", getattr(inv, key))].append(key)

    for (kind, wanted), paths in groups.items():
        if kind == "number":
            found = len(_number_positions(spaced, wanted))  # type: ignore[arg-type]
        elif kind == "date":
            found = len(_date_positions(t, wanted))  # type: ignore[arg-type]
        elif kind == "unit":
            found = _count_word(t, str(wanted))
        elif str(wanted).isdigit():
            found = len(re.findall(rf"(?<!\d){wanted}\s?%", t))
        else:
            phrases = (str(wanted), *_VAT_PHRASES.get(str(wanted), ()))
            found = sum(_count_word(t, w) for w in phrases)
        if found < len(paths):
            missing.extend(paths)
    return sorted(set(missing), key=missing.index)
