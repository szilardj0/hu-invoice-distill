"""Record generator: labels must be correct by construction (SPEC §5.1)."""

from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import get_args

import pytest

from hu_invoice.config import GenerationConfig, load_config
from hu_invoice.generator.records import GeneratedRecord, generate_record, generate_records
from hu_invoice.generator.vocab import CATALOG
from hu_invoice.schema import Invoice, VatRate
from hu_invoice.validators import is_valid_tax_number, validate_invoice

CONFIG_PATH = Path(__file__).parents[1] / "configs" / "generation.yaml"
SAMPLE = 4000


@pytest.fixture(scope="module")
def cfg() -> GenerationConfig:
    return load_config(CONFIG_PATH, GenerationConfig)


@pytest.fixture(scope="module")
def sample(cfg: GenerationConfig) -> list[GeneratedRecord]:
    return list(generate_records(cfg, SAMPLE))


def _share(records: list[GeneratedRecord], pred: object) -> float:
    assert callable(pred)
    return sum(1 for r in records if pred(r)) / len(records)


# ---------------------------------------------------------------- correctness


def test_every_record_passes_all_validators(sample: list[GeneratedRecord]) -> None:
    failures = {r.record_id: validate_invoice(r.invoice) for r in sample}
    failures = {k: v for k, v in failures.items() if v}
    assert failures == {}, list(failures.items())[:3]


def test_records_survive_a_json_round_trip(sample: list[GeneratedRecord]) -> None:
    for r in sample[:500]:
        assert Invoice.model_validate_json(r.invoice.model_dump_json()) == r.invoice


def test_huf_amounts_are_whole_forints(sample: list[GeneratedRecord]) -> None:
    for r in sample:
        if r.invoice.currency != "HUF":
            continue
        for li in r.invoice.line_items:
            assert li.net_amount == li.net_amount.to_integral_value()
            assert li.vat_amount is None or li.vat_amount == li.vat_amount.to_integral_value()
        assert r.invoice.total_gross == r.invoice.total_gross.to_integral_value()


def test_foreign_currency_amounts_have_at_most_two_decimals(
    sample: list[GeneratedRecord],
) -> None:
    for r in sample:
        if r.invoice.currency == "HUF":
            continue
        for amount in (r.invoice.total_net, r.invoice.total_vat, r.invoice.total_gross):
            assert amount == amount.quantize(Decimal("0.01"))


def test_issue_dates_fall_in_configured_range(
    cfg: GenerationConfig, sample: list[GeneratedRecord]
) -> None:
    for r in sample:
        assert cfg.date_range.start <= r.invoice.issue_date <= cfg.date_range.end


# ---------------------------------------------------------------- determinism


def test_same_seed_and_index_give_the_same_record(cfg: GenerationConfig) -> None:
    assert generate_record(cfg, 17) == generate_record(cfg, 17)


def test_record_does_not_depend_on_how_many_are_generated(cfg: GenerationConfig) -> None:
    assert list(generate_records(cfg, 30))[25] == generate_record(cfg, 25)


def test_different_seed_gives_different_records(cfg: GenerationConfig) -> None:
    other = cfg.model_copy(update={"seed": cfg.seed + 1})
    assert generate_record(cfg, 3).invoice != generate_record(other, 3).invoice


def test_record_ids_are_unique_and_stable(sample: list[GeneratedRecord]) -> None:
    ids = [r.record_id for r in sample]
    assert len(set(ids)) == len(ids)
    assert ids[0] == "rec-000000"


# ---------------------------------------------------------------- distributions (SPEC §5.1)


def test_about_ten_percent_eur(sample: list[GeneratedRecord]) -> None:
    assert 0.07 < _share(sample, lambda r: r.invoice.currency == "EUR") < 0.14


def test_about_five_percent_storno_or_modifying(sample: list[GeneratedRecord]) -> None:
    share = _share(sample, lambda r: r.invoice.invoice_type in ("storno", "modifying"))
    assert 0.03 < share < 0.07


def test_about_ten_percent_have_dropped_optional_fields(sample: list[GeneratedRecord]) -> None:
    assert 0.07 < _share(sample, lambda r: r.dropped_optional) < 0.13


def test_line_counts_span_one_to_fifteen(sample: list[GeneratedRecord]) -> None:
    counts = Counter(
        len(r.invoice.line_items) for r in sample if r.invoice.invoice_type != "advance"
    )
    assert min(counts) == 1 and max(counts) == 15
    assert counts[1] > counts[5] > counts[15]


def test_every_nav_vat_code_occurs(sample: list[GeneratedRecord]) -> None:
    seen = {li.vat_rate for r in sample for li in r.invoice.line_items}
    assert seen == set(get_args(VatRate))


def test_mixed_vat_rates_occur_on_one_invoice(sample: list[GeneratedRecord]) -> None:
    assert any(len({li.vat_rate for li in r.invoice.line_items}) > 1 for r in sample)


# ---------------------------------------------------------------- scenario invariants


def test_aam_sellers_charge_no_vat_and_have_vat_code_1(sample: list[GeneratedRecord]) -> None:
    aam = [r for r in sample if r.scenario == "aam_seller"]
    assert aam
    for r in aam:
        assert {li.vat_rate for li in r.invoice.line_items} == {"AAM"}
        assert r.invoice.seller.tax_number is not None
        assert r.invoice.seller.tax_number.split("-")[1] == "1"
        assert r.invoice.total_vat == 0


def test_eu_scenarios_have_a_foreign_eu_buyer(sample: list[GeneratedRecord]) -> None:
    eu = [r for r in sample if r.scenario in ("eu_goods", "eu_services", "eu_other")]
    assert eu
    for r in eu:
        assert r.invoice.buyer.tax_number is None
        assert r.invoice.buyer.eu_vat_number is not None
        assert not r.invoice.buyer.eu_vat_number.startswith("HU")


def test_export_buyers_are_outside_the_eu(sample: list[GeneratedRecord]) -> None:
    for r in sample:
        if r.scenario in ("export_goods", "third_country"):
            assert r.invoice.buyer.tax_number is None
            assert r.invoice.buyer.eu_vat_number is None


def test_private_buyers_have_no_tax_identifiers(sample: list[GeneratedRecord]) -> None:
    private = [r for r in sample if r.private_buyer]
    assert private
    for r in private:
        assert r.invoice.buyer.tax_number is None
        assert r.invoice.buyer.eu_vat_number is None


def test_fad_lines_only_go_to_vat_registered_hungarian_buyers(
    sample: list[GeneratedRecord],
) -> None:
    fad = [r for r in sample if any(li.vat_rate == "FAD" for li in r.invoice.line_items)]
    assert fad
    for r in fad:
        assert r.invoice.buyer.tax_number is not None


def test_storno_invoices_have_negative_totals(sample: list[GeneratedRecord]) -> None:
    storno = [r for r in sample if r.invoice.invoice_type == "storno"]
    assert storno
    for r in storno:
        assert r.invoice.total_net < 0


def test_sole_traders_use_sole_proprietor_county_codes(sample: list[GeneratedRecord]) -> None:
    sole = [r.invoice.seller for r in sample if r.invoice.seller.name.endswith(" e.v.")]
    assert sole
    for party in sole:
        assert party.tax_number is not None and is_valid_tax_number(party.tax_number)
        county = int(party.tax_number[-2:])
        assert 22 <= county <= 44  # 22-40 by county, 41-44 Budapest


def test_zero_rate_only_from_its_legal_start_date(sample: list[GeneratedRecord]) -> None:
    # NAV: 0 % for daily newspapers from 2024-01-01, prescription drugs from 2026-09-01.
    starts = {"Napilap": date(2024, 1, 1), "Vényköteles gyógyszer": date(2026, 9, 1)}
    seen_rates: dict[str, set[str]] = {"Napilap": set(), "Vényköteles gyógyszer": set()}
    for r in sample:
        for li in r.invoice.line_items:
            if li.vat_rate == "0":
                assert li.description in starts
                assert (
                    r.invoice.delivery_date is None
                    or r.invoice.delivery_date >= starts[li.description]
                )
            if li.description in starts and li.vat_rate.isdigit():  # not AAM sellers
                seen_rates[li.description].add(li.vat_rate)
    assert seen_rates["Vényköteles gyógyszer"] == {"0", "5"}  # the range straddles 2026-09-01


def test_reverse_charge_is_decided_per_invoice(sample: list[GeneratedRecord]) -> None:
    for r in sample:
        rates = {li.vat_rate for li in r.invoice.line_items if li.description in _CONSTRUCTION}
        assert not ("FAD" in rates and len(rates) > 1), r.record_id


_CONSTRUCTION = {
    i.description for items in CATALOG.values() for i in items if i.construction_service
}


def test_modifying_invoices_are_never_full_reversals(sample: list[GeneratedRecord]) -> None:
    modifying = [r for r in sample if r.invoice.invoice_type == "modifying"]
    assert len(modifying) >= 50
    for r in modifying:
        lines = r.invoice.line_items
        if len(lines) > 1:
            assert any(li.net_amount > 0 for li in lines), r.record_id
            assert any(li.net_amount < 0 for li in lines), r.record_id
    # Single-line ones are partial changes: some go up, most go down.
    signs = {r.invoice.total_net > 0 for r in modifying if len(r.invoice.line_items) == 1}
    assert signs == {True, False}


def test_delivery_dates_do_not_precede_the_range(
    cfg: GenerationConfig, sample: list[GeneratedRecord]
) -> None:
    deliveries = [r.invoice.delivery_date for r in sample if r.invoice.delivery_date]
    assert min(deliveries) >= cfg.date_range.start
    assert min(deliveries) == cfg.date_range.start  # clamped, not just lucky
