"""The extraction prompt shared by every model (SPEC §2): teacher, base and fine-tuned student.

Changing the prompt changes every model's score; bump PROMPT_VERSION so cached calls and
results made with the old prompt are not mixed with new ones.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from hu_invoice.schema import Invoice

PROMPT_VERSION = "extract-v2"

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
- Never compute a value the invoice does not print: a line's VAT amount or gross amount that \
is not printed for that line is null, even when you could calculate it.
- The text may come from OCR. Write what the invoice says, not the OCR mistakes: inside \
numbers, dates, tax numbers and bank accounts read O as 0, l or I as 1, S as 5 and B as 8; \
write Hungarian words and names with their accents even where the text lost them \
("Rakoczi ut" -> "Rákóczi út", "fo" -> "fő").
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


def _strict(node: Any, date_format: bool) -> Any:
    """Drop what strict JSON-schema decoding may not support: titles and string formats.

    A date keeps its meaning through a description; with `date_format` it also keeps
    `"format": "date"`, which llama-server and vLLM turn into a grammar.
    """
    if isinstance(node, dict):
        out = {k: _strict(v, date_format) for k, v in node.items() if k != "title"}
        if out.pop("format", None) == "date":
            if date_format:
                out["format"] = "date"
            out["description"] = "ISO date, YYYY-MM-DD"
        return out
    if isinstance(node, list):
        return [_strict(v, date_format) for v in node]
    return node


def extraction_schema(date_format: bool = False) -> dict[str, Any]:
    """The output JSON schema, derived from schema.Invoice (the single source of truth).

    Every property is required and every object closed, as strict decoding demands; null
    is allowed where the schema allows None. `date_format` constrains dates to YYYY-MM-DD;
    Groq's strict mode does not accept it, so the default (sent to the teacher) leaves it out.
    """
    schema: dict[str, Any] = _strict(Invoice.model_json_schema(), date_format)
    return schema


def response_format(date_format: bool = False) -> dict[str, Any]:
    """OpenAI-style `response_format` for schema-constrained decoding.

    Groq (strict mode), llama-server and vLLM all accept the default, so every model can
    decode under the same constraint.
    """
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "invoice",
            "strict": True,
            "schema": extraction_schema(date_format),
        },
    }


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
