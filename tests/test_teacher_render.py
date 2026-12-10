from typing import Any

import pytest

from hu_invoice.config import GenerationConfig, load_config
from hu_invoice.generator.records import GeneratedRecord, generate_record
from hu_invoice.generator.teacher_render import (
    build_request,
    check_render,
    clean_text,
    drop_normal_type_line,
    invented_values,
    mislabeled_values,
)
from hu_invoice.schema import Invoice
from tests.fake_teacher import hungarian_facts

# The conftest invoice as a teacher might write it (email style): every value, nothing invented.
GOOD_EMAIL = """Tisztelt Kovács és Társa Bt.!

Mellékelten küldjük a 2026. március 2-án kiállított számlánkat.

SZÁMLA
Sorszám: SZ-2026/00042
Kiállítás dátuma: 2026.03.02.
Teljesítés dátuma: 2026.03.02.
Fizetési határidő: 2026.03.10.
Fizetési mód: átutalás
Pénznem: HUF

Eladó: Példa Szoftver Kft., 1052 Budapest, Váci utca 12. 3/4.
Adószám: 12345676-2-41, közösségi adószám: HU12345676
Bankszámla: 11773009-12345676

Vevő: Kovács és Társa Bt., 2000 Szentendre, Fő tér 1.
Adószám: 24680242-2-13

1. Szoftverfejlesztés: 2 óra x 15 000 Ft, ÁFA 27%, nettó 30 000, ÁFA 8 100, bruttó 38 100
2. Szakkönyv előfizetés: 1 hó x 50 000 Ft, ÁFA 5%, nettó 50 000, ÁFA 2 500, bruttó 52 500

Nettó összesen: 80 000 Ft, ÁFA összesen: 10 600 Ft, fizetendő: 90 600 Ft

Üdvözlettel:
Példa Szoftver Kft.
"""


@pytest.fixture
def inv(invoice_data: dict[str, Any]) -> Invoice:
    return Invoice.model_validate(invoice_data)


@pytest.fixture(scope="module")
def records() -> list[GeneratedRecord]:
    cfg = load_config(__import__("pathlib").Path("configs/generation.yaml"), GenerationConfig)
    return [generate_record(cfg, i) for i in range(150)]


def test_good_email_passes(inv: Invoice) -> None:
    assert check_render(inv, GOOD_EMAIL) == []


def test_missing_value_is_reported(inv: Invoice) -> None:
    text = GOOD_EMAIL.replace("Adószám: 24680242-2-13\n", "")
    assert check_render(inv, text) == ["missing:buyer.tax_number"]


def test_invented_tax_number_and_due_date_are_reported(inv: Invoice) -> None:
    text = GOOD_EMAIL + "Ügyintéző adószáma: 87654321-1-42\nKövetkező esedékesség: 2026.04.10.\n"
    assert check_render(inv, text) == ["invented:87654321-1-42", "invented:2026.04.10."]


def test_named_and_impossible_dates_are_checked(inv: Invoice) -> None:
    assert invented_values(inv, "Kelt: 2026. március 2.") == []
    assert invented_values(inv, "Kelt: 2026. március 3.") == ["2026. március 3."]
    assert invented_values(inv, "Kelt: 2026.02.30.") == ["2026.02.30."]


def test_identifiers_inside_known_values_are_fine(inv: Invoice) -> None:
    # The seller's EU VAT number contains its törzsszám; an account may be written with spaces.
    assert invented_values(inv, "HU12345676, 11773009 12345676") == []
    assert invented_values(inv, "Számla: 12345678-12345678") == ["12345678-12345678"]


def test_notes_extend_the_known_identifiers(inv: Invoice) -> None:
    note = "Az eredeti számla sorszáma: ABC202600017"
    assert invented_values(inv, note) == ["ABC202600017"]
    assert invented_values(inv, note, notes=[note]) == []


@pytest.mark.parametrize(
    ("text", "finish", "reason"),
    [
        (GOOD_EMAIL, "length", "truncated"),
        (GOOD_EMAIL + '{"invoice_number": "x"}', "stop", "json"),
        ("# Számla\n" + GOOD_EMAIL, "stop", "markdown"),
    ],
)
def test_format_problems(inv: Invoice, text: str, finish: str, reason: str) -> None:
    assert check_render(inv, text, finish_reason=finish) == [reason]


def test_empty_text(inv: Invoice) -> None:
    assert check_render(inv, "  \n", finish_reason="length") == ["truncated", "empty"]


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ("Bankszámla: 11773009", "Bankkártya: 11773009", "seller.bank_account"),
        ("Pénznem: HUF", "Áfa: HUF", "currency"),
        ("Adószám: 24680242-2-13", "Eladó adószáma: 24680242-2-13", "buyer.tax_number"),
        ("Fizetési határidő: 2026.03.10.", "Teljesítés: 2026.03.10.", "due_date"),
        ("Fizetési határidő: 2026.03.10.", "Dátum: 2026.03.10.", "due_date"),
    ],
)
def test_mislabeled_values_are_reported(inv: Invoice, old: str, new: str, field: str) -> None:
    assert GOOD_EMAIL.count(old) == 1
    assert f"mislabeled:{field}" in check_render(inv, GOOD_EMAIL.replace(old, new))


def test_values_without_a_label_of_their_own_are_not_judged(inv: Invoice) -> None:
    # A table cell, a sentence and an "a, b" list: none has a "Label:" right before the value.
    text = (
        GOOD_EMAIL
        + "Fizetési adatok  11773009-12345676  HUF\nUtalás a 11773009-12345676 számlára.\n"
    )
    assert mislabeled_values(inv, text) == []
    # Equal issue and delivery dates can't be told apart, so neither is judged.
    assert mislabeled_values(inv, "Teljesítés: 2026.03.02.\nKelt: 2026.03.02.") == []


def test_bank_alone_is_a_valid_account_label(inv: Invoice) -> None:
    assert mislabeled_values(inv, "Bank: 11773009-12345676") == []
    assert mislabeled_values(inv, "Bankfiók: 11773009-12345676") == ["seller.bank_account"]


def test_spaced_identifiers_are_still_judged(inv: Invoice) -> None:
    assert mislabeled_values(inv, "Adószám: 1177 3009 1234 5676") == ["seller.bank_account"]


def test_normal_type_line_is_dropped() -> None:
    text = "SZÁMLA\nSzámla típusa: normál számla\n- Számlatípus: Normál\nSorszám: 1\n"
    assert drop_normal_type_line(text) == "SZÁMLA\nSorszám: 1\n"
    storno = "Számla típusa: sztornó számla\n"
    assert drop_normal_type_line(storno) == storno


def test_clean_text_strips_fences_and_bold() -> None:
    assert clean_text("```text\n**SZÁMLA**\nSorszám: 1\n```\n") == "SZÁMLA\nSorszám: 1\n"


def test_build_request_is_deterministic_and_varies_by_attempt(
    records: list[GeneratedRecord],
) -> None:
    r = records[0]
    assert build_request(r, seed=1) == build_request(r, seed=1)
    variants = {build_request(r, seed=1, attempt=a).messages[1]["content"] for a in range(5)}
    assert len(variants) > 1


def test_prompt_rules_follow_the_invoice_type(records: list[GeneratedRecord]) -> None:
    normal = next(r for r in records if r.invoice.invoice_type == "normal")
    storno = next(r for r in records if r.invoice.invoice_type == "storno")
    assert "never use the words sztornó" in build_request(normal, seed=1).messages[1]["content"]
    storno_prompt = build_request(storno, seed=1).messages[1]["content"]
    assert "sztornó (érvénytelenítő) számla" in storno_prompt
    assert "Az eredeti számla sorszáma:" in storno_prompt


def test_null_fields_are_not_in_the_prompt(records: list[GeneratedRecord]) -> None:
    r = next(r for r in records if r.invoice.buyer.tax_number is None)
    assert "buyer Hungarian tax number" not in build_request(r, seed=1).messages[1]["content"]


def test_a_teacher_translating_the_facts_would_pass(records: list[GeneratedRecord]) -> None:
    """The facts carry every value in a checkable form, and nothing extra."""
    for r in records:
        req = build_request(r, seed=7)
        text = hungarian_facts(req.messages[1]["content"])
        assert check_render(r.invoice, text, req.notes) == [], (r.record_id, text)


def test_copying_the_english_keys_is_rejected(records: list[GeneratedRecord]) -> None:
    req = build_request(records[0], seed=7)
    facts = req.messages[1]["content"].split("Invoice data:\n", 1)[1]
    assert "english" in check_render(records[0].invoice, facts, req.notes)


def test_payment_rule_follows_the_record(records: list[GeneratedRecord]) -> None:
    known = next(r for r in records if r.invoice.payment_method is not None)
    unknown = next(r for r in records if r.invoice.payment_method is None)
    assert "after the label 'Fizetési mód:'" in build_request(known, seed=1).messages[1]["content"]
    prompt = build_request(unknown, seed=1).messages[1]["content"]
    assert "payment method is unknown" in prompt
    assert "Fizetési mód" not in prompt
