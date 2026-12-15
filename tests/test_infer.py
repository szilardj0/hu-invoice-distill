"""infer predict/score on a tiny test set with a mocked endpoint."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from typer.testing import CliRunner

import hu_invoice.infer as infer
from hu_invoice.config import TeacherConfig
from hu_invoice.generator.io import write_jsonl
from hu_invoice.prompts import SYSTEM_PROMPT, build_messages
from hu_invoice.teacher import Teacher
from tests.conftest import make_invoice_data

ROOT = Path(__file__).parents[1]
runner = CliRunner()


def _row(i: int, split: str, family: str = "classic", noise: bool = False) -> dict[str, Any]:
    inv = make_invoice_data()
    inv["invoice_number"] = f"SZ-{i}"
    return {
        "id": f"{split}-{i}",
        "split": split,
        "family": family,
        "noise_ops": ["char_swap"] if noise else [],
        "text": f"SZÁMLA\nSorszám: SZ-{i}\n",
        "invoice": inv,
    }


@pytest.fixture
def paths(tmp_path: Path) -> dict[str, Path]:
    test = tmp_path / "data" / "test" / "test.jsonl"
    write_jsonl(test, [_row(i, "test") for i in range(4)])
    train = tmp_path / "data" / "train" / "train.jsonl"
    families = ["classic", "export", "letter", "classic"]
    write_jsonl(
        train,
        [_row(100 + i, "train", families[i % 4], noise=i == 0) for i in range(8)],
    )
    cfg = yaml.safe_load((ROOT / "configs/teacher/extract_free.yaml").read_text(encoding="utf-8"))
    cfg |= {
        "api_key_env": None,
        "requests_per_minute": None,
        "cache_dir": str(tmp_path / "cache"),
        "cost_log": str(tmp_path / "costs.jsonl"),
    }
    model = tmp_path / "model.yaml"
    model.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return {"test": test, "train": train, "model": model, "results": tmp_path / "results"}


def _answer(request: httpx.Request) -> httpx.Response:
    """Right for every item except SZ-3, which gets prose."""
    text = json.loads(request.content)["messages"][-1]["content"]
    number = text.split("Sorszám: ")[1].strip()
    inv = make_invoice_data() | {"invoice_number": number}
    content = "Nem tudom." if number == "SZ-3" else json.dumps(inv, ensure_ascii=False)
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        },
    )


def _use(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        response: httpx.Response = handler(request)
        return response

    def fake(cfg: TeacherConfig) -> Teacher:
        return Teacher(cfg, client=httpx.Client(transport=httpx.MockTransport(record)))

    monkeypatch.setattr(infer, "Teacher", fake)
    return seen


def _predict(p: dict[str, Path], *extra: str) -> Any:
    args = ["predict", "--model-config", str(p["model"]), "--data", str(p["test"])]
    args += ["--run-id", "r1", "--train", str(p["train"]), "--results", str(p["results"])]
    return runner.invoke(infer.app, [*args, *extra])


def _score(p: dict[str, Path]) -> Any:
    return runner.invoke(infer.app, ["score", "--run-id", "r1", "--results", str(p["results"])])


def test_predict_then_score(paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _use(monkeypatch, _answer)
    result = _predict(paths)
    assert result.exit_code == 0, result.output
    assert len(seen) == 4
    preds = infer.read_jsonl(paths["results"] / "r1" / "predictions_test.jsonl")
    assert [p["id"] for p in preds] == [f"test-{i}" for i in range(4)]
    run = json.loads((paths["results"] / "r1" / "run_test.json").read_text(encoding="utf-8"))
    assert run["shots"] == 0 and run["completed"] == 4

    result = _score(paths)
    assert result.exit_code == 0, result.output
    m = json.loads((paths["results"] / "r1" / "metrics_test.json").read_text(encoding="utf-8"))
    assert m["n"] == 4
    assert m["json_validity"] == 0.75
    assert m["fully_correct"] == 0.75
    assert m["complete"] is True


def test_rerun_is_served_from_cache(
    paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, _answer)
    _predict(paths)
    seen = _use(monkeypatch, _answer)
    assert _predict(paths).exit_code == 0
    assert seen == []


def test_few_shot_uses_clean_train_rows_of_different_families(
    paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _use(monkeypatch, _answer)
    assert _predict(paths, "--shots", "3", "--limit", "1").exit_code == 0
    messages = json.loads(seen[0].content)["messages"]
    assert len(messages) == 1 + 2 * 3 + 1
    run = json.loads((paths["results"] / "r1" / "run_test.json").read_text(encoding="utf-8"))
    assert len(run["shot_ids"]) == 3
    assert "train-100" not in run["shot_ids"]  # the noisy one
    assert all(i.startswith("train-") for i in run["shot_ids"])


def test_more_shots_than_families_fill_up_and_too_many_fail() -> None:
    rows = [_row(i, "train", ["a", "b"][i % 2]) for i in range(5)]
    assert len(infer.pick_shots(rows, 4, seed=1)) == 4
    assert infer.pick_shots(rows, 0, seed=1) == []
    with pytest.raises(Exception, match="only 5"):
        infer.pick_shots(rows, 6, seed=1)


def test_few_shot_examples_must_come_from_train() -> None:
    with pytest.raises(ValueError, match="not from the train split"):
        build_messages("x", [_row(1, "test")])
    assert build_messages("x")[0] == {"role": "system", "content": SYSTEM_PROMPT}


def test_predict_refuses_the_train_split(paths: dict[str, Path]) -> None:
    args = ["predict", "--model-config", str(paths["model"]), "--data", str(paths["train"])]
    result = runner.invoke(infer.app, [*args, "--run-id", "x", "--train", str(paths["train"])])
    assert result.exit_code != 0
    assert "not on the train split" in result.output


def test_endpoint_failure_stops_and_keeps_partial_results(
    paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, lambda _: httpx.Response(400, text="bad request"))
    result = _predict(paths)
    assert result.exit_code == 1
    run = json.loads((paths["results"] / "r1" / "run_test.json").read_text(encoding="utf-8"))
    assert "bad request" in run["stopped_early"]
    assert run["completed"] == 0
    # Scoring a partial run counts the missing items as failures.
    assert _score(paths).exit_code == 0
    m = json.loads((paths["results"] / "r1" / "metrics_test.json").read_text(encoding="utf-8"))
    assert m["missing_predictions"] == 4
    assert m["complete"] is False


def test_score_needs_a_run_and_unchanged_data(
    paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _score(paths).exit_code != 0  # nothing predicted yet
    _use(monkeypatch, _answer)
    _predict(paths)
    write_jsonl(paths["test"], [_row(9, "test")])
    result = _score(paths)
    assert result.exit_code != 0
    assert "changed" in result.output


def test_structured_output_and_param_overrides_reach_the_request(
    paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = yaml.safe_load(paths["model"].read_text(encoding="utf-8"))
    paths["model"].write_text(yaml.safe_dump(cfg | {"structured_output": True}), encoding="utf-8")
    seen = _use(monkeypatch, _answer)
    result = _predict(paths, "--limit", "1", "--param", "temperature=1", "--param", "x=low")
    assert result.exit_code == 0, result.output
    sent = json.loads(seen[0].content)
    assert sent["response_format"]["json_schema"]["strict"] is True
    assert sent["temperature"] == 1
    assert sent["x"] == "low"
    issue_date = sent["response_format"]["json_schema"]["schema"]["properties"]["issue_date"]
    assert "format" not in issue_date


def test_date_format_reaches_the_request(
    paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = yaml.safe_load(paths["model"].read_text(encoding="utf-8"))
    cfg |= {"structured_output": True, "date_format": True}
    paths["model"].write_text(yaml.safe_dump(cfg), encoding="utf-8")
    seen = _use(monkeypatch, _answer)
    assert _predict(paths, "--limit", "1").exit_code == 0
    schema = json.loads(seen[0].content)["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["issue_date"]["format"] == "date"
    run = json.loads((paths["results"] / "r1" / "run_test.json").read_text(encoding="utf-8"))
    assert run["model"]["params"]["temperature"] == 1
    assert run["model"]["structured_output"] is True


def test_parse_params() -> None:
    assert infer.parse_params(["a=1", "b=medium", "c=[1, 2]"]) == {
        "a": 1,
        "b": "medium",
        "c": [1, 2],
    }
    with pytest.raises(Exception, match="KEY=VALUE"):
        infer.parse_params(["novalue"])


def test_typical_completion_reads_this_models_calls(tmp_path: Path) -> None:
    log = tmp_path / "costs.jsonl"
    cfg = TeacherConfig.model_validate(
        {"name": "t", "base_url": "http://x/v1", "model": "m", "seed": 1, "cost_log": log}
    )
    assert infer.typical_completion(cfg) is None
    rows = [{"model": "m", "completion_tokens": 100}, {"model": "m", "completion_tokens": 301}]
    write_jsonl(log, [*rows, {"model": "other", "completion_tokens": 9999}])
    assert infer.typical_completion(cfg) == 200  # round(401 / 2)
    write_jsonl(log, [{"model": "other", "completion_tokens": 1}])
    assert infer.typical_completion(cfg) is None


def _run_as(p: dict[str, Path], run_id: str, model: str, *extra: str) -> Any:
    """Predict as another model (a different name, so the cache does not answer for it)."""
    cfg = yaml.safe_load(p["model"].read_text(encoding="utf-8"))
    config = p["model"].with_name(f"{model}.yaml")
    config.write_text(yaml.safe_dump(cfg | {"model": model}), encoding="utf-8")
    args = ["predict", "--model-config", str(config), "--data", str(p["test"])]
    args += ["--run-id", run_id, "--train", str(p["train"]), "--results", str(p["results"])]
    return runner.invoke(infer.app, [*args, *extra])


def _compare(p: dict[str, Path], baseline: str, candidate: str) -> Any:
    args = ["compare", "--baseline", baseline, "--candidate", candidate, "--set", "test"]
    return runner.invoke(infer.app, [*args, "--results", str(p["results"])])


def _all_right(request: httpx.Request) -> httpx.Response:
    text = json.loads(request.content)["messages"][-1]["content"]
    inv = make_invoice_data() | {"invoice_number": text.split("Sorszám: ")[1].strip()}
    return httpx.Response(
        200, json={"choices": [{"message": {"content": json.dumps(inv)}}], "usage": {}}
    )


def test_compare_two_runs_on_the_same_set(
    paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, _answer)
    assert _run_as(paths, "teacher", "big").exit_code == 0
    _use(monkeypatch, _all_right)
    assert _run_as(paths, "student", "small").exit_code == 0
    result = _compare(paths, "teacher", "student")
    assert result.exit_code == 0, result.output
    assert "McNemar p=1.0" in result.output
    path = paths["results"] / "comparisons" / "student__vs__teacher__test.json"
    cmp = json.loads(path.read_text(encoding="utf-8"))
    assert (cmp["baseline"], cmp["candidate"], cmp["set"], cmp["n"]) == (
        "teacher",
        "student",
        "test",
        4,
    )
    assert cmp["a"]["fully_correct"] == 0.75 and cmp["b"]["fully_correct"] == 1.0
    assert cmp["difference"]["fully_correct"]["estimate"] == 0.25
    assert (cmp["fully_correct_only_a"], cmp["fully_correct_only_b"]) == (0, 1)


def test_compare_refuses_other_data_and_partial_runs(
    paths: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(monkeypatch, _answer)
    assert _run_as(paths, "full", "m1").exit_code == 0
    assert _run_as(paths, "short", "m2", "--limit", "2").exit_code == 0
    result = _compare(paths, "full", "short")
    assert result.exit_code != 0 and "different data" in result.output
    _use(monkeypatch, lambda _: httpx.Response(400, text="bad request"))
    assert _run_as(paths, "broken", "m3").exit_code == 1
    result = _compare(paths, "full", "broken")
    assert result.exit_code != 0 and "incomplete" in result.output
    result = _compare(paths, "full", "missing")
    assert result.exit_code != 0 and "run_test.json" in result.output
