"""Shared fixtures. All identifiers are synthetic; check digits were computed by hand.

Hand computations (weights 9,7,3,1,9,7,3; check = (10 - sum % 10) % 10):
- törzsszám 1234567?: 1*9+2*7+3*3+4*1+5*9+6*7+7*3 = 144 -> 6 -> 12345676
- törzsszám 2468024?: 2*9+4*7+6*3+8*1+0*9+2*7+4*3 = 98  -> 2 -> 24680242
- bank block 1177300?: 1*9+1*7+7*3+7*1+3*9+0*7+0*3 = 71  -> 9 -> 11773009
- bank digits 9-15 "1234567" -> same sum as the first törzsszám -> 6 -> 12345676

Line items: 2 x 15 000 @ 27 % -> 30 000 + 8 100 = 38 100
            1 x 50 000 @ 5 %  -> 50 000 + 2 500 = 52 500
Totals: net 80 000, VAT 10 600, gross 90 600.
"""

from typing import Any

import pytest


def make_invoice_data() -> dict[str, Any]:
    """A complete, internally consistent invoice as it would appear in JSON."""
    return {
        "invoice_number": "SZ-2026/00042",
        "invoice_type": "normal",
        "issue_date": "2026-03-02",
        "delivery_date": "2026-03-02",
        "due_date": "2026-03-10",
        "payment_method": "bank_transfer",
        "currency": "HUF",
        "seller": {
            "name": "Példa Szoftver Kft.",
            "tax_number": "12345676-2-41",
            "eu_vat_number": "HU12345676",
            "address": "1052 Budapest, Váci utca 12. 3/4.",
            "bank_account": "11773009-12345676",
        },
        "buyer": {
            "name": "Kovács és Társa Bt.",
            "tax_number": "24680242-2-13",
            "eu_vat_number": None,
            "address": "2000 Szentendre, Fő tér 1.",
            "bank_account": None,
        },
        "line_items": [
            {
                "description": "Szoftverfejlesztés",
                "quantity": 2,
                "unit": "óra",
                "unit_price_net": 15000,
                "vat_rate": "27",
                "net_amount": 30000,
                "vat_amount": 8100,
                "gross_amount": 38100,
            },
            {
                "description": "Szakkönyv előfizetés",
                "quantity": 1,
                "unit": "hó",
                "unit_price_net": 50000,
                "vat_rate": "5",
                "net_amount": 50000,
                "vat_amount": 2500,
                "gross_amount": 52500,
            },
        ],
        "total_net": 80000,
        "total_vat": 10600,
        "total_gross": 90600,
    }


@pytest.fixture
def invoice_data() -> dict[str, Any]:
    return make_invoice_data()
