from pathlib import Path

from hu_invoice.config import GenerationConfig, load_config
from hu_invoice.generator.io import read_records, write_jsonl
from hu_invoice.generator.records import generate_record


def test_records_round_trip_through_jsonl(tmp_path: Path) -> None:
    cfg = load_config(Path("configs/generation.yaml"), GenerationConfig)
    records = [generate_record(cfg, i) for i in range(30)]
    path = tmp_path / "sub" / "records.jsonl"
    assert write_jsonl(path, (r.to_json_dict() for r in records)) == 30
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")  # blank line
    assert list(read_records(path)) == records
