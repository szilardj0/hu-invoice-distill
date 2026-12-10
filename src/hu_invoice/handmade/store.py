"""Files of the hand-made test set, text extraction from exports, and the label checker.

Layout under the root directory (data/handmade/ by default):

    cards.html          printable data cards (from `handmade cards`)
    layouts.csv         layout id -> tool used (filled in by the user)
    exports/<id>.pdf    what the user exported from a tool (.pdf or .txt)
    texts/<id>.txt      text extracted from the export (input of the test set)
    items/<id>.json     label + review state of one invoice
    test_handmade.jsonl the finished test set (from `handmade build`)

Ids are hm-001... for card invoices and own-001... for invoices the user made up.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from pypdf import PdfReader

from hu_invoice.generator.teacher_render import invented_values, mislabeled_values
from hu_invoice.schema import Invoice
from hu_invoice.validators import validate_invoice
from hu_invoice.value_presence import missing_values

ID_PATTERN = re.compile(r"^(hm|own)-\d{3}$")
EXPORT_SUFFIXES = (".pdf", ".txt")


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def cards(self) -> Path:
        return self.root / "cards.html"

    @property
    def layouts(self) -> Path:
        return self.root / "layouts.csv"

    @property
    def exports(self) -> Path:
        return self.root / "exports"

    @property
    def texts(self) -> Path:
        return self.root / "texts"

    @property
    def items(self) -> Path:
        return self.root / "items"

    @property
    def test_set(self) -> Path:
        return self.root / "test_handmade.jsonl"

    def item(self, item_id: str) -> Path:
        return self.items / f"{item_id}.json"

    def text(self, item_id: str) -> Path:
        return self.texts / f"{item_id}.txt"


# ---------------------------------------------------------------- items


def new_item(item_id: str, source: str, layout: str | None = None) -> dict[str, Any]:
    return {
        "id": item_id,
        "source": source,  # "card" or "own"
        "layout": layout,
        "category": None,
        "record_id": None,
        "notes": [],  # legally required notes printed on the card (e.g. original invoice no.)
        "invoice": None,  # the label; None until an "own" invoice is labeled
        "checks": [],  # [{"step": 1|2, "date": ..., "fingerprint": ...}]
        "comment": "",
    }


def load_item(paths: Paths, item_id: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(paths.item(item_id).read_text(encoding="utf-8"))
    return data


def save_item(paths: Paths, item: dict[str, Any]) -> None:
    paths.items.mkdir(parents=True, exist_ok=True)
    path = paths.item(item["id"])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(item, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    tmp.replace(path)


def item_ids(paths: Paths) -> list[str]:
    ids = {p.stem for p in paths.items.glob("*.json")} if paths.items.exists() else set()
    return sorted(ids, key=lambda i: (not i.startswith("hm"), i))


def read_text(paths: Paths, item_id: str) -> str | None:
    path = paths.text(item_id)
    return path.read_text(encoding="utf-8") if path.exists() else None


def fingerprint(item: dict[str, Any], text: str | None) -> str:
    """Changes whenever the label or the text changes: an old check no longer counts."""
    blob = json.dumps(item["invoice"], sort_keys=True, ensure_ascii=False) + "\x00" + (text or "")
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def valid_checks(item: dict[str, Any], text: str | None) -> int:
    """How many review steps (0-2) were done on exactly this label and text."""
    current = fingerprint(item, text)
    steps = {c["step"] for c in item["checks"] if c["fingerprint"] == current}
    return 2 if steps >= {1, 2} else 1 if 1 in steps else 0


def add_check(item: dict[str, Any], text: str | None, today: date) -> int:
    step = valid_checks(item, text) + 1
    if step > 2:
        return 2
    item["checks"] = [c for c in item["checks"] if c["fingerprint"] == fingerprint(item, text)]
    item["checks"].append(
        {"step": step, "date": today.isoformat(), "fingerprint": fingerprint(item, text)}
    )
    return step


# ---------------------------------------------------------------- extraction


def extract_text(path: Path) -> str:
    """Plain text of an export. PDFs keep their layout (column gaps), like a real text dump."""
    if path.suffix.lower() == ".pdf":
        reader = PdfReader(path)
        pages = [page.extract_text(extraction_mode="layout") for page in reader.pages]
        text = "\n".join(pages)
    else:
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1250")  # Hungarian Windows default in older editors
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip("\n") + "\n"


def extract_all(paths: Paths) -> dict[str, list[str]]:
    """(Re)extract every export; create an empty item for a new own-NNN export."""
    report: dict[str, list[str]] = {"extracted": [], "new_own": [], "bad_name": [], "unknown": []}
    paths.texts.mkdir(parents=True, exist_ok=True)
    for path in sorted(paths.exports.glob("*")) if paths.exports.exists() else []:
        if path.suffix.lower() not in EXPORT_SUFFIXES or not ID_PATTERN.match(path.stem):
            report["bad_name"].append(path.name)
            continue
        item_id = path.stem
        if not paths.item(item_id).exists():
            if item_id.startswith("own"):
                save_item(paths, new_item(item_id, "own"))
                report["new_own"].append(item_id)
            else:
                report["unknown"].append(path.name)
                continue
        paths.text(item_id).write_text(extract_text(path), encoding="utf-8", newline="\n")
        report["extracted"].append(item_id)
    return report


# ---------------------------------------------------------------- checks


@dataclass
class CheckResult:
    """Blocking problems must be fixed; warnings must be looked at, then may be accepted."""

    status: str  # "no_text", "needs_label", "problems", "warnings", "ok"
    problems: list[dict[str, str]] = field(default_factory=list)
    warnings: list[dict[str, str]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"status": self.status, "problems": self.problems, "warnings": self.warnings}


def _value_at(data: Any, path: str) -> str:
    for part in re.findall(r"[^.\[\]]+", path):
        data = data[int(part)] if part.isdigit() else data[part]
    return str(data)


# Hungarian text for the validation errors a user typically meets in the review form.
_MESSAGES = {
    "missing": "Kötelező mező, nem lehet üres",
    "decimal_parsing": "Számot várok (pl. 12 500 vagy 12,5)",
    "date_from_datetime_parsing": "Dátumot várok (ÉÉÉÉ-HH-NN)",
    "date_parsing": "Dátumot várok (ÉÉÉÉ-HH-NN)",
    "literal_error": "Nem megengedett érték",
    "string_type": "Szöveget várok",
}


def check_item(item: dict[str, Any], text: str | None) -> CheckResult:
    if text is None:
        return CheckResult("no_text")
    if item["invoice"] is None:
        return CheckResult("needs_label")
    try:
        inv = Invoice.model_validate(item["invoice"])
    except ValidationError as exc:
        problems = [
            {"field": ".".join(map(str, e["loc"])), "message": _MESSAGES.get(e["type"], e["msg"])}
            for e in exc.errors()
        ]
        return CheckResult("problems", problems=problems)
    data = item["invoice"]
    problems = [
        {"field": p, "message": f"Nem található a szövegben: {_value_at(data, p)}"}
        for p in missing_values(inv, text)
    ]
    warnings = [
        {"field": "", "message": f"A szövegben van, a címkében nincs: {v}"}
        for v in invented_values(inv, text, item.get("notes", []))
    ]
    warnings += [
        {"field": f, "message": "Az érték mellett más címke áll"}
        for f in mislabeled_values(inv, text)
    ]
    warnings += [{"field": i.field, "message": i.message} for i in validate_invoice(inv)]
    status = "problems" if problems else "warnings" if warnings else "ok"
    return CheckResult(status, problems, warnings)
