"""Hungarian number and date formats used when rendering invoices (SPEC §5.2).

Every style parses back with normalize.parse_hu_number / parse_hu_date; plain_dot needs
dot_decimal=True, as machine exports do.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

NUMBER_STYLES = ("space_comma", "dot_comma", "plain_comma", "plain_dot")
"""1 234 567,50 / 1.234.567,50 / 1234567,5 (trailing zeros trimmed) / 1234567.50."""

DATE_STYLES = ("dotted", "spaced", "long", "iso")
"""2026.12.08. / 2026. 12. 08. / 2026. december 8. / 2026-12-08."""

MONTHS = (
    "január", "február", "március", "április", "május", "június",
    "július", "augusztus", "szeptember", "október", "november", "december",
)  # fmt: skip

_THOUSANDS = {"space_comma": " ", "dot_comma": ".", "plain_comma": "", "plain_dot": ""}


def _group(digits: str, sep: str) -> str:
    if not sep:
        return digits
    head = len(digits) % 3 or 3
    parts = [digits[:head]] + [digits[i : i + 3] for i in range(head, len(digits), 3)]
    return sep.join(parts)


def format_amount(value: Decimal, style: str, decimals: int) -> str:
    """Format with a fixed number of decimals (plain_comma trims trailing zeros)."""
    if style not in _THOUSANDS:
        raise ValueError(f"Unknown number style: {style!r}")
    quantum = Decimal(1).scaleb(-decimals)
    q = value.quantize(quantum, rounding=ROUND_HALF_UP)
    sign = "-" if q < 0 else ""
    integer, _, fraction = f"{abs(q):f}".partition(".")
    if style == "plain_comma":
        fraction = fraction.rstrip("0")
    point = "." if style == "plain_dot" else ","
    body = _group(integer, _THOUSANDS[style])
    return f"{sign}{body}{point}{fraction}" if fraction else f"{sign}{body}"


def format_quantity(value: Decimal, style: str) -> str:
    """Format with only the decimals the value needs (2 -> "2", 2.5 -> "2,5")."""
    exponent = value.normalize().as_tuple().exponent
    decimals = max(0, -exponent) if isinstance(exponent, int) else 0
    return format_amount(value, style, decimals)


def format_date(d: date, style: str) -> str:
    if style == "dotted":
        return f"{d.year}.{d.month:02d}.{d.day:02d}."
    if style == "spaced":
        return f"{d.year}. {d.month:02d}. {d.day:02d}."
    if style == "long":
        return f"{d.year}. {MONTHS[d.month - 1]} {d.day}."
    if style == "iso":
        return d.isoformat()
    raise ValueError(f"Unknown date style: {style!r}")
