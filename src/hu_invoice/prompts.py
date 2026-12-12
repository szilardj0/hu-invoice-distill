"""The extraction prompt shared by every model (SPEC §2): teacher, base and fine-tuned student.

Changing the prompt changes every model's score; bump PROMPT_VERSION so cached calls and
results made with the old prompt are not mixed with new ones.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any

PROMPT_VERSION = "extract-v1"

Message = dict[str, str]

SYSTEM_PROMPT = """\
You extract data from Hungarian invoices. The user sends the plain text of one invoice (from a \
PDF, an email or OCR, so it may contain typos and broken layout). Reply with one JSON object \
and nothing else: no Markdown, no comments.

The object has exactly these keys:
{
  "invoice_number": string,
  "invoice_type": "normal" | "storno" | "modifying" | "advance",
  "issue_date": "YYYY-MM-DD",          // számla kelte
  "delivery_date": "YYYY-MM-DD" | null, // teljesítés dátuma
  "due_date": "YYYY-MM-DD" | null,      // fizetési határidő
  "payment_method": "bank_transfer" | "cash" | "card" | "other" | null,
  "currency": "HUF" | "EUR" | "USD",
  "seller": Party,                      // eladó, szállító, kiállító
  "buyer": Party,                       // vevő, megrendelő
  "line_items": [LineItem, ...],
  "total_net": number,
  "total_vat": number,
  "total_gross": number
}
Party = {"name": string, "tax_number": string | null, "eu_vat_number": string | null, \
"address": string | null, "bank_account": string | null}
LineItem = {"description": string, "quantity": number, "unit": string | null, \
"unit_price_net": number, "vat_rate": VatRate, "net_amount": number, \
"vat_amount": number | null, "gross_amount": number | null}

Rules:
- Copy values as printed; never invent one. A field the invoice does not show is null.
- Numbers are JSON numbers in plain form: "1 234 567,50 Ft" -> 1234567.5. Hungarian uses a \
decimal comma. Amounts on storno (sztornó) and credited lines are negative when printed so.
- tax_number is the Hungarian adószám "12345678-2-41"; eu_vat_number is e.g. "HU12345678"; \
bank_account is "12345678-12345678[-12345678]" or an IBAN, as printed.
- invoice_type: "storno" for sztornó/érvénytelenítő számla, "modifying" for módosító számla, \
"advance" for előlegszámla, else "normal".
- payment_method: átutalás -> "bank_transfer", készpénz -> "cash", bankkártya/kártya -> \
"card", anything else printed -> "other".
- VatRate is one of "27", "18", "5", "0" (a percentage) or a code: "AAM" (alanyi adómentes), \
"TAM" (tárgyi adómentes), "KBAET" (Közösségen belüli adómentes termékértékesítés), "KBAUK" \
(the same for new means of transport), "EAM" (EU-n kívüli export), "NAM" (other \
international exemption), "ATK" (ÁFA tv. hatályán kívüli), "EUFAD37" (reverse charge in \
another member state, 37. §), "EUFADE" (other reverse charge in another member state), "EUE" \
(another member state, not reverse charge), "HO" (third country), "FAD" (belföldi fordított \
adózás).
"""


def user_message(text: str) -> Message:
    return {"role": "user", "content": text}


def assistant_message(invoice: Mapping[str, Any]) -> Message:
    """The target answer: compact JSON with readable accents, as the student is trained on."""
    return {"role": "assistant", "content": json.dumps(invoice, ensure_ascii=False)}


def build_messages(text: str, examples: Sequence[Mapping[str, Any]] = ()) -> list[Message]:
    """System prompt, optional few-shot turns (train rows with "text" and "invoice"), the input.

    Few-shot examples must come from the train split (CLAUDE.md, golden rule 1).
    """
    for ex in examples:
        if ex.get("split") != "train":
            raise ValueError(f"few-shot example {ex.get('id')!r} is not from the train split")
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for ex in examples:
        messages += [user_message(str(ex["text"])), assistant_message(ex["invoice"])]
    messages.append(user_message(text))
    return messages
