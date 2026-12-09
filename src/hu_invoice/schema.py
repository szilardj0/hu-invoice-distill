"""Output schema for Hungarian invoice extraction: the single source of truth.

Changing anything here invalidates generated data and results (CLAUDE.md, golden rule 5).
VAT codes follow NAV Online Számla 3.0; see docs/decisions.md (2026-12-08).
"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, PlainSerializer, WithJsonSchema


def _decimal_to_json_number(value: Decimal) -> int | float:
    """Whole amounts become ints (90600, not 90600.0); others become floats.

    Pydantic parses JSON floats back via str(), so a value whose float repr
    round-trips is read back exactly. Values that don't fit a float (beyond ~15
    significant digits) are refused rather than silently rounded.
    """
    if value == value.to_integral_value():
        return int(value)
    as_float = float(value)
    if Decimal(repr(as_float)) != value:
        raise ValueError(f"{value} has more precision than a JSON number can carry exactly")
    return as_float


Money = Annotated[
    Decimal,
    PlainSerializer(_decimal_to_json_number, when_used="json"),
    WithJsonSchema({"type": "number"}),
]
"""A Decimal in Python and a plain JSON number on the wire. Used for all amounts and quantities."""

VatRate = Literal[
    # vatPercentage
    "27", "18", "5", "0",
    # vatExemption/case
    "AAM", "TAM", "KBAET", "KBAUK", "EAM", "NAM",
    # vatOutOfScope/case
    "ATK", "EUFAD37", "EUFADE", "EUE", "HO",
    # vatDomesticReverseCharge (ÁFA tv. 142. §)
    "FAD",
]  # fmt: skip

InvoiceType = Literal["normal", "storno", "modifying", "advance"]
PaymentMethod = Literal["bank_transfer", "cash", "card", "other"]
Currency = Literal["HUF", "EUR", "USD"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Party(_Strict):
    name: str
    tax_number: str | None
    """Hungarian adószám, e.g. "12345678-2-41"."""
    eu_vat_number: str | None
    """e.g. "HU12345678"."""
    address: str | None
    bank_account: str | None
    """"12345678-12345678[-12345678]" or an IBAN."""


class LineItem(_Strict):
    description: str
    quantity: Money
    unit: str | None
    """e.g. "db", "óra", "kg", "hó"."""
    unit_price_net: Money
    vat_rate: VatRate
    net_amount: Money
    vat_amount: Money | None
    gross_amount: Money | None


class Invoice(_Strict):
    invoice_number: str
    invoice_type: InvoiceType
    issue_date: date
    """Számla kelte."""
    delivery_date: date | None
    """Teljesítés dátuma."""
    due_date: date | None
    """Fizetési határidő."""
    payment_method: PaymentMethod | None
    currency: Currency
    seller: Party
    buyer: Party
    line_items: list[LineItem]
    total_net: Money
    total_vat: Money
    total_gross: Money
