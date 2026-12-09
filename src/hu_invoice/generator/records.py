"""Generate random, internally consistent ground-truth invoices (SPEC §5.1).

Labels are correct by construction: every amount is computed from quantities and prices with
the same rounding a real invoicing tool uses, and every identifier has valid check digits.
Each record is seeded by (config seed, index), so record i is the same however many are made.
"""

import random
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, TypeVar

from hu_invoice.config import GenerationConfig, Scenario
from hu_invoice.generator import vocab
from hu_invoice.generator.vocab import CatalogItem, ForeignBuyer
from hu_invoice.schema import Currency, Invoice, InvoiceType, LineItem, Party, VatRate
from hu_invoice.validators import giro_check_digit, tax_number_check_digit

K = TypeVar("K")

_EU_SCENARIOS = frozenset({"eu_goods", "eu_services", "eu_other"})
_DOMESTIC_BUYER_SCENARIOS = frozenset({"domestic", "aam_seller", "tam_service"})


@dataclass(frozen=True)
class GeneratedRecord:
    """A ground-truth invoice plus how it was generated (used for breakdowns, not training)."""

    record_id: str
    scenario: Scenario
    sector: str
    private_buyer: bool
    dropped_optional: bool
    invoice: Invoice

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "id": self.record_id,
            "scenario": self.scenario,
            "sector": self.sector,
            "private_buyer": self.private_buyer,
            "dropped_optional": self.dropped_optional,
            "invoice": self.invoice.model_dump(mode="json"),
        }


# ---------------------------------------------------------------- small helpers


def _weighted(rng: random.Random, weights: Mapping[K, float]) -> K:
    keys = list(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys])[0]


def _digits(rng: random.Random, n: int) -> str:
    return "".join(str(rng.randint(0, 9)) for _ in range(n))


def _quantum(currency: Currency) -> Decimal:
    return Decimal(1) if currency == "HUF" else Decimal("0.01")


def _round(value: Decimal, currency: Currency) -> Decimal:
    return value.quantize(_quantum(currency), rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- identifiers


def _torzsszam(rng: random.Random, sole_trader: bool) -> str:
    # Company numbers start with 1-3; sole traders' with 6-9 (new ones with 9).
    first = rng.choice("6789" if sole_trader else "123")
    seven = first + _digits(rng, 6)
    return seven + str(tax_number_check_digit(seven))


def _tax_number(torzsszam: str, vat_code: int, county: int) -> str:
    return f"{torzsszam}-{vat_code}-{county:02d}"


def _bank_account(rng: random.Random, three_blocks: bool) -> str:
    head = rng.choice(vocab.BANK_CODES) + _digits(rng, 4)
    first = head + str(giro_check_digit(head))
    if three_blocks:
        rest = _digits(rng, 15)  # digit 24 checks digits 9-23; digit 16 is free
        tail = rest + str(giro_check_digit(rest))
        return f"{first}-{tail[:8]}-{tail[8:]}"
    rest = _digits(rng, 7)
    return f"{first}-{rest}{giro_check_digit(rest)}"


def iban_from_hu_account(account: str) -> str:
    """HU IBAN for a domestic account; a 2x8 account is right-padded with zeros."""
    bban = account.replace("-", "").ljust(24, "0")
    rearranged = bban + "HU00"
    check = 98 - int("".join(str(int(c, 36)) for c in rearranged)) % 97
    return f"HU{check:02d}{bban}"


def _foreign_eu_vat(rng: random.Random, country: str) -> str:
    digits = _digits(rng, vocab.EU_VAT_DIGITS[country])
    return f"ATU{digits}" if country == "AT" else f"{country}{digits}"


# ---------------------------------------------------------------- parties


@dataclass(frozen=True)
class _Place:
    address: str
    county: int  # NAV county code for a company here (02-20, or 41-44 for Budapest)
    budapest: bool


def _place(rng: random.Random) -> _Place:
    street = f"{rng.choice(vocab.STREETS)} {rng.randint(1, 160)}."
    if rng.random() < 0.3:
        street += f" {rng.randint(1, 8)}/{rng.randint(1, 30)}."
    if rng.random() < vocab.BUDAPEST_SHARE:
        postal = f"1{rng.randint(1, 23):02d}{rng.randint(1, 9)}"
        return _Place(f"{postal} Budapest, {street}", rng.choice((41, 42, 43)), budapest=True)
    town = rng.choice(vocab.TOWNS)
    postal = rng.choice(town.postal_codes)
    return _Place(f"{postal} {town.name}, {street}", town.county_code, budapest=False)


def _person_name(rng: random.Random) -> str:
    return f"{rng.choice(vocab.SURNAMES)} {rng.choice(vocab.GIVEN_NAMES)}"


def _company_name(rng: random.Random, sector: str) -> str:
    form = _weighted(rng, dict(vocab.LEGAL_FORMS))
    word = rng.choice(vocab.SECTOR_WORDS[sector])
    if rng.random() < 0.2:
        word += " és Szolgáltató"
    pattern = rng.random()
    if pattern < 0.55:
        return f"{rng.choice(vocab.COMPANY_STEMS)} {word} {form}"
    if pattern < 0.8:
        return f"{rng.choice(vocab.SURNAMES)} {word} {form}"
    return f"{rng.choice(vocab.SURNAMES)} és Társa {rng.choice(('Bt.', 'Kft.'))}"


def _hungarian_party(
    rng: random.Random,
    cfg: GenerationConfig,
    sector: str,
    *,
    vat_code: int,
    eu_vat: bool,
    bank_account: bool,
    iban: bool,
) -> Party:
    sole = rng.random() < cfg.sole_trader_rate
    place = _place(rng)
    name = f"{_person_name(rng)} e.v." if sole else _company_name(rng, sector)
    if sole and not place.budapest:
        county = place.county + 20
    elif not sole and name.endswith(("Zrt.", "Nyrt.")) and rng.random() < cfg.large_taxpayer_rate:
        county = rng.choice((44, 51))  # large-taxpayer directorates
    else:
        county = place.county
    torzsszam = _torzsszam(rng, sole)
    account = None
    if bank_account:
        account = _bank_account(rng, rng.random() < cfg.three_block_account_rate)
        if iban:
            account = iban_from_hu_account(account)
    return Party(
        name=name,
        tax_number=_tax_number(torzsszam, vat_code, county),
        eu_vat_number=f"HU{torzsszam}" if eu_vat else None,
        address=place.address,
        bank_account=account,
    )


def _private_party(rng: random.Random) -> Party:
    return Party(
        name=_person_name(rng),
        tax_number=None,
        eu_vat_number=None,
        address=_place(rng).address,
        bank_account=None,
    )


def _foreign_party(rng: random.Random, buyer: ForeignBuyer) -> Party:
    return Party(
        name=buyer.name,
        tax_number=None,
        eu_vat_number=_foreign_eu_vat(rng, buyer.country) if buyer.eu else None,
        address=buyer.address,
        bank_account=None,
    )


# ---------------------------------------------------------------- line items


def _pool(rng: random.Random, scenario: Scenario, sector: str) -> list[CatalogItem]:
    """Distinct candidate items, sector items first, so descriptions never repeat."""
    fixed: dict[str, Sequence[CatalogItem]] = {
        "tam_service": vocab.TAM_ITEMS,
        "eu_goods": vocab.EU_GOODS_ITEMS,
        "export_goods": vocab.EU_GOODS_ITEMS,
        "eu_services": vocab.EU_SERVICES_ITEMS,
        "eu_other": vocab.EUE_ITEMS,
        "third_country": vocab.HO_ITEMS,
        "intl_other": vocab.NAM_ITEMS,
    }
    if scenario in fixed:
        return rng.sample(list(fixed[scenario]), len(fixed[scenario]))
    own = rng.sample(list(vocab.CATALOG[sector]), len(vocab.CATALOG[sector]))
    others = [i for s, items in vocab.CATALOG.items() if s != sector for i in items]
    return own + rng.sample(others, len(others))


def _scenario_code(rng: random.Random, cfg: GenerationConfig, scenario: Scenario) -> VatRate | None:
    """The VAT code every line of a non-domestic scenario carries (None: per item)."""
    codes: dict[str, VatRate] = {
        "aam_seller": "AAM",
        "tam_service": "TAM",
        "eu_goods": "KBAET",
        "export_goods": "EAM",
        "eu_other": "EUE",
        "third_country": "HO",
        "intl_other": "NAM",
    }
    if scenario == "eu_services":
        return "EUFADE" if rng.random() < cfg.eufade_rate else "EUFAD37"
    return codes.get(scenario)


def _quantity(rng: random.Random, cfg: GenerationConfig, item: CatalogItem) -> Decimal:
    if item.divisible and rng.random() < cfg.fractional_quantity_rate:
        return Decimal(rng.choice(("0.5", "1.5", "2.5", "3.25", "4.5", "7.5", "12.5")))
    if item.price_max < 2000:
        return Decimal(rng.randint(5, 200))
    return Decimal(rng.choice((1, 1, 1, 1, 2, 2, 3, 4, 5, 6, 8, 10, 12, 20)))


def _unit_price(rng: random.Random, item: CatalogItem, currency: Currency) -> Decimal:
    huf = rng.randint(item.price_min, item.price_max)
    if currency == "HUF":
        step = 100 if huf >= 10000 else 10 if huf >= 1000 else 1
        return Decimal(max(step, huf // step * step))
    return _round(Decimal(huf) / vocab.HUF_PER[currency], currency)


def _line(
    rng: random.Random,
    cfg: GenerationConfig,
    item: CatalogItem,
    code: VatRate,
    currency: Currency,
    *,
    quantity: Decimal | None = None,
) -> LineItem:
    qty = _quantity(rng, cfg, item) if quantity is None else quantity
    price = _unit_price(rng, item, currency)
    net = _round(qty * price, currency)
    vat = _round(net * Decimal(code) / 100, currency) if code.isdigit() else Decimal(0)
    return LineItem(
        description=item.description,
        quantity=qty,
        unit=item.unit,
        unit_price_net=price,
        vat_rate=code,
        net_amount=net,
        vat_amount=vat,
        gross_amount=net + vat,
    )


def _negated(item: LineItem) -> LineItem:
    return item.model_copy(
        update={
            "quantity": -item.quantity,
            "net_amount": -item.net_amount,
            "vat_amount": None if item.vat_amount is None else -item.vat_amount,
            "gross_amount": None if item.gross_amount is None else -item.gross_amount,
        }
    )


def _lines(
    rng: random.Random,
    cfg: GenerationConfig,
    scenario: Scenario,
    sector: str,
    currency: Currency,
    invoice_type: InvoiceType,
    fad_allowed: bool,
    delivery: date,
) -> list[LineItem]:
    fixed_code = _scenario_code(rng, cfg, scenario)
    if invoice_type == "advance":
        code: VatRate = fixed_code or "27"
        return [_line(rng, cfg, vocab.ADVANCE_ITEM, code, currency, quantity=Decimal(1))]
    if scenario == "eu_goods" and rng.random() < cfg.kbauk_rate:
        return [_line(rng, cfg, vocab.NEW_VEHICLE_ITEM, "KBAUK", currency, quantity=Decimal(1))]

    n = 1 + _weighted(rng, dict(enumerate(cfg.line_count_weights)))
    pool = _pool(rng, scenario, sector)[:n]
    # Domestic reverse charge (Áfa tv. 142. §) covers the whole construction job, not single lines.
    reverse_charge = fad_allowed and rng.random() < cfg.fad_invoice_rate
    lines = []
    for item in pool:
        if fixed_code is not None:
            code = fixed_code
        elif item.construction_service and reverse_charge:
            code = "FAD"
        elif item.zero_rated_from is not None and delivery >= item.zero_rated_from:
            code = "0"
        else:
            code = item.vat  # type: ignore[assignment]  # catalogue codes are VatRate values
        lines.append(_line(rng, cfg, item, code, currency))
    if scenario == "domestic" and len(lines) < 15 and rng.random() < cfg.atk_line_rate:
        lines.append(_line(rng, cfg, rng.choice(vocab.ATK_ITEMS), "ATK", currency))

    if invoice_type == "storno":
        lines = [_negated(li) for li in lines]
    elif invoice_type == "modifying":
        lines = _modified(rng, lines, currency)
    return lines


def _with_amounts(li: LineItem, quantity: Decimal, price: Decimal, currency: Currency) -> LineItem:
    net = _round(quantity * price, currency)
    rate = li.vat_rate
    vat = _round(net * Decimal(rate) / 100, currency) if rate.isdigit() else Decimal(0)
    return li.model_copy(
        update={
            "quantity": quantity,
            "unit_price_net": price,
            "net_amount": net,
            "vat_amount": vat,
            "gross_amount": net + vat,
        }
    )


def _modified(rng: random.Random, lines: list[LineItem], currency: Currency) -> list[LineItem]:
    """A modifying invoice: never a full reversal (that would be a storno).

    With several lines, a strict subset is credited and the rest are billed as additions.
    A single line gets a partial quantity change or a unit-price correction, up or down.
    """
    if len(lines) > 1:
        k = rng.randint(1, len(lines) - 1)
        return [_negated(li) if i < k else li for i, li in enumerate(lines)]
    li = lines[0]
    if li.quantity > 1 and li.quantity == li.quantity.to_integral_value() and rng.random() < 0.6:
        delta = Decimal(rng.randint(1, int(li.quantity) - 1))
        qty = -delta if rng.random() < 0.7 else delta
        return [_with_amounts(li, qty, li.unit_price_net, currency)]
    share = Decimal(rng.choice(("0.05", "0.1", "0.15", "0.2", "0.25")))
    price = max(_round(li.unit_price_net * share, currency), _quantum(currency))
    sign = -1 if rng.random() < 0.7 else 1
    return [_with_amounts(li, li.quantity, sign * price, currency)]


# ---------------------------------------------------------------- dates and numbers


def _dates(
    rng: random.Random, cfg: GenerationConfig, payment: str
) -> tuple[date, date, date | None]:
    span = (cfg.date_range.end - cfg.date_range.start).days
    issue = cfg.date_range.start + timedelta(days=rng.randint(0, span))
    lag = timedelta(days=rng.choice((0, 0, 0, 0, 1, 2, 3, 5, 7, 8)))
    delivery = max(cfg.date_range.start, issue - lag)  # the range bounds every date
    due: date | None
    if payment in ("cash", "card"):
        due = issue if rng.random() < 0.6 else None
    elif payment == "bank_transfer":
        due = issue + timedelta(days=rng.choice((8, 8, 15, 15, 30, 30, 45, 60)))
    else:
        due = issue + timedelta(days=rng.choice((0, 8, 30)))
    return issue, delivery, due


def _invoice_number(rng: random.Random, year: int) -> str:
    pattern = rng.choice(vocab.INVOICE_NUMBER_PATTERNS)
    return pattern.format(
        year=year, n=rng.randint(1, 9999), prefix=rng.choice(vocab.INVOICE_NUMBER_PREFIXES)
    )


# ---------------------------------------------------------------- dropping optional fields


def _drop_optional(rng: random.Random, inv: Invoice, rate: float) -> Invoice:
    """Null out a random non-empty subset of optional fields."""
    droppable = [
        "delivery_date",
        "due_date",
        "payment_method",
        "seller.address",
        "seller.bank_account",
        "seller.eu_vat_number",
        "buyer.address",
        "line.unit",
        "line.vat_and_gross",
    ]
    chosen = [f for f in droppable if rng.random() < rate] or [rng.choice(droppable)]
    data = inv.model_dump()
    for f in chosen:
        if f == "line.unit":
            for li in data["line_items"]:
                li["unit"] = None
        elif f == "line.vat_and_gross":
            for li in data["line_items"]:
                li["vat_amount"] = li["gross_amount"] = None
        elif "." in f:
            party, key = f.split(".")
            data[party][key] = None
        else:
            data[f] = None
    return Invoice.model_validate(data)


# ---------------------------------------------------------------- the record


def generate_record(cfg: GenerationConfig, index: int) -> GeneratedRecord:
    rng = random.Random(f"{cfg.seed}:{index}")
    scenario: Scenario = _weighted(rng, cfg.scenario_weights)
    sector = rng.choice(vocab.SECTORS)
    domestic = scenario in _DOMESTIC_BUYER_SCENARIOS
    currency: Currency = _weighted(
        rng, cfg.currency_weights if domestic else cfg.foreign_currency_weights
    )
    invoice_type: InvoiceType = _weighted(rng, cfg.invoice_type_weights)
    payment = _weighted(rng, cfg.payment_method_weights)

    iban_rate = cfg.iban_rate if currency == "HUF" else cfg.foreign_iban_rate
    seller = _hungarian_party(
        rng,
        cfg,
        sector,
        vat_code=1 if scenario == "aam_seller" else 2,
        eu_vat=scenario in _EU_SCENARIOS
        or (scenario != "aam_seller" and rng.random() < cfg.seller_eu_vat_rate),
        bank_account=True,
        iban=rng.random() < iban_rate,
    )

    private_buyer = domestic and rng.random() < cfg.private_buyer_rate
    if private_buyer:
        buyer = _private_party(rng)
    elif domestic:
        buyer = _hungarian_party(
            rng,
            cfg,
            rng.choice(vocab.SECTORS),
            vat_code=2,
            eu_vat=rng.random() < cfg.buyer_eu_vat_rate,
            bank_account=rng.random() < cfg.buyer_bank_account_rate,
            iban=False,
        )
    else:
        wanted_eu = scenario in _EU_SCENARIOS
        candidates = [b for b in vocab.FOREIGN_BUYERS if b.eu == wanted_eu]
        buyer = _foreign_party(rng, rng.choice(candidates))

    # Domestic reverse charge needs a VAT-registered Hungarian buyer.
    fad_allowed = scenario == "domestic" and buyer.tax_number is not None
    issue, delivery, due = _dates(rng, cfg, payment)
    lines = _lines(rng, cfg, scenario, sector, currency, invoice_type, fad_allowed, delivery)

    zero = Decimal(0)
    total_net = sum((li.net_amount for li in lines), zero)
    total_vat = sum((li.vat_amount or zero for li in lines), zero)
    invoice = Invoice(
        invoice_number=_invoice_number(rng, issue.year),
        invoice_type=invoice_type,
        issue_date=issue,
        delivery_date=delivery,
        due_date=due,
        payment_method=payment,
        currency=currency,
        seller=seller,
        buyer=buyer,
        line_items=lines,
        total_net=total_net,
        total_vat=total_vat,
        total_gross=total_net + total_vat,
    )

    dropped = rng.random() < cfg.missing_optional.invoice_rate
    if dropped:
        invoice = _drop_optional(rng, invoice, cfg.missing_optional.field_rate)

    return GeneratedRecord(
        record_id=f"rec-{index:06d}",
        scenario=scenario,
        sector=sector,
        private_buyer=private_buyer,
        dropped_optional=dropped,
        invoice=invoice,
    )


def generate_records(cfg: GenerationConfig, n: int) -> Iterator[GeneratedRecord]:
    for i in range(n):
        yield generate_record(cfg, i)
