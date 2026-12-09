"""Read and write the generator's JSONL files."""

import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from hu_invoice.generator.records import GeneratedRecord
from hu_invoice.schema import Invoice


def record_from_json(data: dict[str, Any]) -> GeneratedRecord:
    """Inverse of GeneratedRecord.to_json_dict."""
    return GeneratedRecord(
        record_id=data["id"],
        scenario=data["scenario"],
        sector=data["sector"],
        private_buyer=data["private_buyer"],
        dropped_optional=data["dropped_optional"],
        invoice=Invoice.model_validate(data["invoice"]),
    )


def read_records(path: Path) -> Iterator[GeneratedRecord]:
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield record_from_json(json.loads(line))


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    """Write rows as UTF-8 JSONL with readable accents; returns the row count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    return n
