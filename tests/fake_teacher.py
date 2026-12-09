"""A stand-in for the render teacher: turns the prompt's English-keyed facts into Hungarian."""

import re

# Longest keys first, so "seller name" is replaced before "seller".
_KEYS = [
    (r"delivery \(fulfilment\) date:", "Teljesítés:"),
    (r"payment due date:", "Határidő:"),
    (r"invoice number:", "Számla sorszáma:"),
    (r"invoice type:", "Típus:"),
    (r"issue date:", "Kelt:"),
    (r"payment method:", "Fizetési mód:"),
    (r"currency:", "Pénznem:"),
    (r"(seller|buyer) name:", None),
    (r"(seller|buyer) Hungarian tax number:", "Adószám:"),
    (r"(seller|buyer) EU VAT number:", "Közösségi adószám:"),
    (r"(seller|buyer) bank account:", "Bankszámla:"),
    (r"(seller|buyer) address:", "Cím:"),
    (r"item (\d+):", None),
    (r"net unit price", "egységár"),
    (r"VAT amount", "adó"),
    (r"gross \(amount payable\)", "fizetendő"),
    (r"\bgross\b", "bruttó"),
    (r"\bVAT\b", "ÁFA"),
    (r"\bnet\b", "nettó"),
    (r"\bquantity\b", "menny."),
    (r"totals:", "Összesen:"),
    (r"required note:", "Megjegyzés:"),
]
_ROLE = {"seller": "Eladó:", "buyer": "Vevő:"}


def hungarian_facts(prompt: str) -> str:
    """What a teacher that only translates the data block's keys would write."""
    text = prompt.split("Invoice data:\n", 1)[1]
    for pattern, replacement in _KEYS:
        if pattern.startswith("(seller|buyer) name"):
            text = re.sub(pattern, lambda m: _ROLE[m.group(1)], text)
        elif pattern.startswith("item"):
            text = re.sub(pattern, lambda m: f"{m.group(1)}.", text)
        else:
            assert replacement is not None
            text = re.sub(pattern, replacement, text)
    return text
