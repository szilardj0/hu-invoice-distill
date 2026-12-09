"""Consistency checks for invoices (SPEC §4).

Used to check generated data, to score the consistency of model outputs, and to annotate
demo output. Rules and their official sources are logged in docs/decisions.md (2026-12-08).
Identifier checks judge the value, not its formatting: they accept exactly what the
normalize.py canonicalizers accept (any whitespace or "-" separators, any case).
"""

import re
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from hu_invoice.normalize import (
    normalize_bank_account,
    normalize_eu_vat_number,
    normalize_tax_number,
)
from hu_invoice.schema import Invoice, LineItem, Party

# ---------------------------------------------------------------- check digits

_GIRO_WEIGHTS = (9, 7, 3, 1)


def giro_check_digit(digits: str) -> int:
    """Check digit with weights 9,7,3,1 repeating from the left: (10 - sum % 10) % 10.

    The same rule covers the törzsszám (over 7 digits) and each part of a domestic bank
    account number (35/2017 MNB rendelet, 1. melléklet 1. pont).
    """
    total = sum(int(d) * _GIRO_WEIGHTS[i % 4] for i, d in enumerate(digits))
    return (10 - total % 10) % 10


def tax_number_check_digit(first_seven: str) -> int:
    """Check digit (8th digit) of a törzsszám: weights 9,7,3,1,9,7,3."""
    return giro_check_digit(first_seven)


# ---------------------------------------------------------------- tax number


def _valid_county(code: int) -> bool:
    # NAV Online Számla spec §4.1: 02-20 companies, 22-40 sole proprietors, 41-44, 51.
    return 2 <= code <= 20 or 22 <= code <= 44 or code == 51


def _valid_torzsszam(eight: str) -> bool:
    return tax_number_check_digit(eight[:7]) == int(eight[7])


def _tax_digits(value: str) -> str | None:
    """The 11 digits of a tax number, or None if it isn't shaped like one."""
    try:
        return normalize_tax_number(value).replace("-", "")
    except ValueError:
        return None


def is_valid_tax_number(value: str) -> bool:
    """Hungarian adószám NNNNNNNN-N-NN: törzsszám check digit, VAT code 1-5, county code."""
    d = _tax_digits(value)
    if d is None:
        return False
    return _valid_torzsszam(d[:8]) and 1 <= int(d[8]) <= 5 and _valid_county(int(d[9:]))


# ---------------------------------------------------------------- EU VAT number

_EU_COUNTRIES = frozenset({
    "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "EL", "ES", "FI", "FR", "HR", "HU",
    "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK",
    "XI",  # Northern Ireland (goods)
})  # fmt: skip


def _canonical_eu_vat(value: str) -> str | None:
    try:
        return normalize_eu_vat_number(value)
    except ValueError:
        return None


def is_valid_eu_vat_number(value: str) -> bool:
    """HU numbers: HU + törzsszám with a valid check digit. Other EU countries: format only."""
    vat = _canonical_eu_vat(value)
    if vat is None or vat[:2] not in _EU_COUNTRIES:
        return False
    country, number = vat[:2], vat[2:]
    if country == "HU":
        return re.fullmatch(r"[0-9]{8}", number) is not None and _valid_torzsszam(number)
    return True


# ---------------------------------------------------------------- bank accounts


def _canonical_account(value: str) -> str | None:
    """ "8-8" / "8-8-8" digits or a compact upper-case IBAN, or None if neither shape."""
    try:
        return normalize_bank_account(value)
    except ValueError:
        return None


def _valid_domestic_digits(d: str) -> bool:
    if giro_check_digit(d[:7]) != int(d[7]):
        return False
    if len(d) == 16:
        return giro_check_digit(d[8:15]) == int(d[15])
    # 3x8: digit 24 covers digits 9-23; digit 16 is free.
    return giro_check_digit(d[8:23]) == int(d[23])


def is_valid_hu_bank_account(value: str) -> bool:
    """Domestic account number (pénzforgalmi jelzőszám), 2x8 or 3x8 digits."""
    account = _canonical_account(value)
    if account is None or not account[0].isdigit():
        return False
    return _valid_domestic_digits(account.replace("-", ""))


def _iban_mod97(iban: str) -> int:
    rearranged = iban[4:] + iban[:4]
    return int("".join(str(int(c, 36)) for c in rearranged)) % 97


def is_valid_iban(value: str) -> bool:
    """IBAN with ISO 7064 mod-97 check; HU IBANs must also embed a valid domestic account."""
    iban = _canonical_account(value)
    if iban is None or not iban[0].isalpha() or _iban_mod97(iban) != 1:
        return False
    if not iban.startswith("HU"):
        return True
    bban = iban[4:]
    if len(bban) != 24 or not bban.isascii() or not bban.isdigit():
        return False
    # A 2x8 account is right-padded with eight zeros (decree point 2 c).
    as_2x8 = bban.endswith("00000000") and _valid_domestic_digits(bban[:16])
    return as_2x8 or _valid_domestic_digits(bban)


def is_valid_bank_account(value: str) -> bool:
    return is_valid_hu_bank_account(value) or is_valid_iban(value)


# ---------------------------------------------------------------- whole invoice

IssueCode = Literal[
    "tax_number_invalid",
    "eu_vat_invalid",
    "eu_vat_mismatch",
    "bank_account_invalid",
    "line_net_mismatch",
    "line_vat_rate_mismatch",
    "line_gross_mismatch",
    "total_net_mismatch",
    "total_vat_mismatch",
    "total_gross_mismatch",
    "due_before_issue",
    "delivery_far_from_issue",
]

DELIVERY_WINDOW_DAYS = 90
"""Max days between delivery and issue date, either way. A sanity bound, not a legal rule."""


class Issue(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: IssueCode
    field: str
    message: str


def _tolerance(currency: str) -> Decimal:
    return Decimal(1) if currency == "HUF" else Decimal("0.01")


def _party_issues(party: Party, prefix: str) -> list[Issue]:
    issues: list[Issue] = []
    tax_digits = None if party.tax_number is None else _tax_digits(party.tax_number)
    tax_ok = party.tax_number is not None and is_valid_tax_number(party.tax_number)
    if party.tax_number is not None and not tax_ok:
        issues.append(
            Issue(
                code="tax_number_invalid",
                field=f"{prefix}.tax_number",
                message=f"Invalid Hungarian tax number: {party.tax_number!r}",
            )
        )
    if party.eu_vat_number is not None:
        if not is_valid_eu_vat_number(party.eu_vat_number):
            issues.append(
                Issue(
                    code="eu_vat_invalid",
                    field=f"{prefix}.eu_vat_number",
                    message=f"Invalid EU VAT number: {party.eu_vat_number!r}",
                )
            )
        elif (
            tax_ok
            and tax_digits is not None
            # A VAT group member (VAT code 4) shows the group's community VAT number, which
            # carries the group's törzsszám, not its own (NAV Online Számla spec 2.1.4).
            and tax_digits[8] != "4"
            and (eu_vat := normalize_eu_vat_number(party.eu_vat_number)).startswith("HU")
            and eu_vat[2:] != tax_digits[:8]
        ):
            issues.append(
                Issue(
                    code="eu_vat_mismatch",
                    field=f"{prefix}.eu_vat_number",
                    message=(
                        f"EU VAT number {party.eu_vat_number!r} does not match "
                        f"tax number {party.tax_number!r}"
                    ),
                )
            )
    if party.bank_account is not None and not is_valid_bank_account(party.bank_account):
        issues.append(
            Issue(
                code="bank_account_invalid",
                field=f"{prefix}.bank_account",
                message=f"Invalid bank account: {party.bank_account!r}",
            )
        )
    return issues


def _expected_vat(item: LineItem) -> Decimal:
    """VAT implied by the rate code.

    Exempt, out-of-scope (EUE and HO included) and domestic reverse-charge lines must carry
    zero line VAT: NAV Online Számla spec, errors 71 and 72, warning 595.
    """
    if item.vat_rate.isdigit():
        return item.net_amount * Decimal(item.vat_rate) / 100
    return Decimal(0)


def _line_issues(item: LineItem, i: int, tol: Decimal) -> list[Issue]:
    issues: list[Issue] = []
    field = f"line_items[{i}]"
    computed_net = item.quantity * item.unit_price_net
    if abs(computed_net - item.net_amount) > tol:
        issues.append(
            Issue(
                code="line_net_mismatch",
                field=f"{field}.net_amount",
                message=f"quantity x unit price = {computed_net}, but net is {item.net_amount}",
            )
        )
    if item.vat_amount is not None:
        expected = _expected_vat(item)
        if abs(expected - item.vat_amount) > tol:
            issues.append(
                Issue(
                    code="line_vat_rate_mismatch",
                    field=f"{field}.vat_amount",
                    message=f"VAT code {item.vat_rate} implies {expected}, got {item.vat_amount}",
                )
            )
        if (
            item.gross_amount is not None
            and abs(item.net_amount + item.vat_amount - item.gross_amount) > tol
        ):
            issues.append(
                Issue(
                    code="line_gross_mismatch",
                    field=f"{field}.gross_amount",
                    message=(
                        f"net + VAT = {item.net_amount + item.vat_amount}, "
                        f"but gross is {item.gross_amount}"
                    ),
                )
            )
    return issues


def _total_issues(inv: Invoice, tol: Decimal) -> list[Issue]:
    issues: list[Issue] = []
    lines = inv.line_items
    # Rounding can drift by up to one unit per line (SPEC §4).
    total_tol = tol * max(len(lines), 1)

    sum_net = sum((li.net_amount for li in lines), Decimal(0))
    if abs(sum_net - inv.total_net) > total_tol:
        issues.append(
            Issue(
                code="total_net_mismatch",
                field="total_net",
                message=f"Line nets sum to {sum_net}, but total net is {inv.total_net}",
            )
        )

    vats = [li.vat_amount for li in lines]
    if all(v is not None for v in vats):
        sum_vat = sum((v for v in vats if v is not None), Decimal(0))
        if abs(sum_vat - inv.total_vat) > total_tol:
            issues.append(
                Issue(
                    code="total_vat_mismatch",
                    field="total_vat",
                    message=f"Line VAT sums to {sum_vat}, but total VAT is {inv.total_vat}",
                )
            )

    gross_problems: list[str] = []
    if abs(inv.total_net + inv.total_vat - inv.total_gross) > total_tol:
        gross_problems.append(f"net + VAT = {inv.total_net + inv.total_vat}")
    grosses = [li.gross_amount for li in lines]
    if all(g is not None for g in grosses):
        sum_gross = sum((g for g in grosses if g is not None), Decimal(0))
        if abs(sum_gross - inv.total_gross) > total_tol:
            gross_problems.append(f"line grosses sum to {sum_gross}")
    if gross_problems:
        issues.append(
            Issue(
                code="total_gross_mismatch",
                field="total_gross",
                message=f"{'; '.join(gross_problems)}, but total gross is {inv.total_gross}",
            )
        )
    return issues


def _date_issues(issue_date: date, delivery: date | None, due: date | None) -> list[Issue]:
    issues: list[Issue] = []
    if due is not None and due < issue_date:
        issues.append(
            Issue(
                code="due_before_issue",
                field="due_date",
                message=f"Due date {due} is before issue date {issue_date}",
            )
        )
    if delivery is not None and abs((delivery - issue_date).days) > DELIVERY_WINDOW_DAYS:
        issues.append(
            Issue(
                code="delivery_far_from_issue",
                field="delivery_date",
                message=(
                    f"Delivery date {delivery} is more than {DELIVERY_WINDOW_DAYS} days "
                    f"from issue date {issue_date}"
                ),
            )
        )
    return issues


def validate_invoice(inv: Invoice) -> list[Issue]:
    """All consistency issues in an invoice. An empty list means it passes every check."""
    tol = _tolerance(inv.currency)
    issues = _party_issues(inv.seller, "seller") + _party_issues(inv.buyer, "buyer")
    for i, item in enumerate(inv.line_items):
        issues += _line_issues(item, i, tol)
    issues += _total_issues(inv, tol)
    issues += _date_issues(inv.issue_date, inv.delivery_date, inv.due_date)
    return issues
