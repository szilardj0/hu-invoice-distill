"""teacher-render CLI against a fake OpenAI-compatible server (no network, no model)."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from typer.testing import CliRunner

from hu_invoice.config import GenerationConfig, TeacherConfig, load_config
from hu_invoice.generator import cli
from hu_invoice.generator.io import read_records, write_jsonl
from hu_invoice.generator.records import generate_record
from hu_invoice.teacher import Teacher
from tests.fake_teacher import hungarian_facts

ROOT = Path(__file__).parents[1]
runner = CliRunner()


def _facts_or_junk(request: httpx.Request) -> httpx.Response:
    """Copy the prompt facts (a passing render) for some prompts, junk for the rest."""
    prompt = json.loads(request.content)["messages"][1]["content"]
    facts = hungarian_facts(prompt)
    good = "Tone: formal" in prompt  # about a third of prompts: a deterministic mix
    text = f"```\n**SZÁMLA**\n{facts}```" if good else "Kedves Vevő! Küldöm a számlát."
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        },
    )


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    gen = load_config(ROOT / "configs" / "generation.yaml", GenerationConfig)
    records = tmp_path / "records.jsonl"
    write_jsonl(records, (generate_record(gen, i).to_json_dict() for i in range(40)))
    data = yaml.safe_load((ROOT / "configs/teacher/render_local.yaml").read_text(encoding="utf-8"))
    data |= {"cache_dir": str(tmp_path / "cache"), "cost_log": str(tmp_path / "costs.jsonl")}
    config = tmp_path / "teacher.yaml"
    config.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return {"records": records, "config": config, "out": tmp_path / "renders"}


def _use_handler(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        response: httpx.Response = handler(request)
        return response

    def fake_teacher(cfg: TeacherConfig) -> Teacher:
        client = httpx.Client(transport=httpx.MockTransport(record))
        return Teacher(cfg, client=client, sleep=lambda _: None)

    monkeypatch.setattr(cli, "Teacher", fake_teacher)
    return seen


def _invoke(paths: dict[str, Path], *extra: str, input: str | None = None) -> Any:
    args = ["teacher-render", "--config", str(paths["config"]), "--records", str(paths["records"])]
    return runner.invoke(cli.app, [*args, "--out", str(paths["out"]), *extra], input=input)


def test_keeps_passing_renders_and_logs_the_rest(
    setup: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _use_handler(monkeypatch, _facts_or_junk)
    result = _invoke(setup, "-n", "30")
    assert result.exit_code == 0, result.output
    out = setup["out"]
    kept = [json.loads(s) for s in (out / "renders.jsonl").read_text(encoding="utf-8").splitlines()]
    rejects = [
        json.loads(s) for s in (out / "rejects.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    manifest = json.loads((out / "MANIFEST.json").read_text(encoding="utf-8"))

    assert kept and rejects
    assert all("**" not in r["text"] and "```" not in r["text"] for r in kept)
    assert all(r["problems"] for r in rejects)
    assert manifest["calls"] == len(seen) == len(kept) + len(rejects)
    assert manifest["kept"] == len(kept)
    assert manifest["records_chosen"] == 30
    assert manifest["stopped_early"] is None
    assert "missing:invoice_number" in manifest["reject_reasons"]
    by_id = {r.record_id: r for r in read_records(setup["records"])}
    assert all(r["id"] in by_id for r in kept)


def test_rerun_is_served_from_cache(
    setup: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_handler(monkeypatch, _facts_or_junk)
    assert _invoke(setup, "-n", "10").exit_code == 0
    first = (setup["out"] / "renders.jsonl").read_text(encoding="utf-8")
    seen = _use_handler(monkeypatch, _facts_or_junk)
    assert _invoke(setup, "-n", "10").exit_code == 0
    assert seen == []
    assert (setup["out"] / "renders.jsonl").read_text(encoding="utf-8") == first


def test_teacher_failure_stops_and_keeps_partial_output(
    setup: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_handler(monkeypatch, lambda _: httpx.Response(400, text="model not loaded"))
    result = _invoke(setup, "-n", "5")
    assert result.exit_code == 1
    manifest = json.loads((setup["out"] / "MANIFEST.json").read_text(encoding="utf-8"))
    assert "model not loaded" in manifest["stopped_early"]
    assert manifest["calls"] == 0


def test_more_than_100_calls_needs_confirmation(
    setup: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_config(setup["config"], TeacherConfig).model_copy(
        update={
            "billed_price": TeacherConfig.model_validate(
                {
                    "name": "p",
                    "base_url": "http://x/v1",
                    "model": "m",
                    "seed": 1,
                    "billed_price": {"input": "1", "output": "2"},
                }
            ).billed_price
        }
    )
    asked: list[str] = []
    monkeypatch.setattr(cli.typer, "confirm", lambda text, abort: asked.append(text))
    cli.confirm_spend(cfg, 100, 3000.0, 1000, yes=False)
    assert asked == []
    cli.confirm_spend(cfg, 101, 3000.0, 1000, yes=True)
    assert asked == []
    cli.confirm_spend(cfg, 101, 3000.0, 1000, yes=False)
    assert asked == ["Proceed?"]


def test_declining_the_estimate_aborts(
    setup: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _use_handler(monkeypatch, _facts_or_junk)
    data = yaml.safe_load(setup["config"].read_text(encoding="utf-8"))
    data["billed_price"] = {"input": "1", "output": "2"}
    setup["config"].write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    gen = load_config(ROOT / "configs" / "generation.yaml", GenerationConfig)
    write_jsonl(setup["records"], (generate_record(gen, i).to_json_dict() for i in range(120)))
    result = _invoke(setup, "-n", "120", input="n\n")
    assert result.exit_code == 1
    assert "Estimated billed cost: $" in result.output
    assert seen == []


def test_concurrent_run_matches_sequential(
    setup: dict[str, Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    outputs = []
    for workers in (1, 4):
        data = yaml.safe_load(setup["config"].read_text(encoding="utf-8"))
        data |= {"concurrency": workers, "cache_dir": str(tmp_path / f"cache{workers}")}
        setup["config"].write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        seen = _use_handler(monkeypatch, _facts_or_junk)
        setup["out"] = tmp_path / f"out{workers}"
        assert _invoke(setup, "-n", "20").exit_code == 0
        outputs.append((setup["out"] / "renders.jsonl").read_text(encoding="utf-8"))
        assert seen
    assert outputs[0] == outputs[1]


def test_estimate_shows_expected_and_worst_case(capsys: pytest.CaptureFixture[str]) -> None:
    cfg = TeacherConfig.model_validate(
        {
            "name": "paid",
            "base_url": "http://x/v1",
            "model": "m",
            "seed": 1,
            "billed_price": {"input": "1", "output": "2"},
        }
    )
    # 200 calls x 1000 prompt tokens (3000 chars / 3) = 0.2M input -> $0.20;
    # expected 200 x 500 = 0.1M output -> $0.20; worst 200 x 10000 = 2M output -> $4.00
    cli.confirm_spend(cfg, 200, 3000.0, 10_000, yes=True, typical_completion=500)
    line = capsys.readouterr().out
    assert "Expected billed cost: $0.40" in line
    assert "worst case $4.20" in line


def test_free_model_runs_without_asking(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = TeacherConfig.model_validate(
        {"name": "local", "base_url": "http://x/v1", "model": "m", "seed": 1}
    )

    def no_prompt(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a free run must not ask for confirmation")

    monkeypatch.setattr(cli.typer, "confirm", no_prompt)
    cli.confirm_spend(cfg, 500, 3000.0, 4096, yes=False)
    assert "Estimated billed cost: $0.00" in capsys.readouterr().out


def test_paid_model_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = TeacherConfig.model_validate(
        {
            "name": "paid",
            "base_url": "http://x/v1",
            "model": "m",
            "seed": 1,
            "billed_price": {"input": "1", "output": "2"},
        }
    )
    asked: list[str] = []
    monkeypatch.setattr(cli.typer, "confirm", lambda text, abort: asked.append(text))
    cli.confirm_spend(cfg, 500, 3000.0, 4096, yes=False)
    assert asked == ["Proceed?"]
