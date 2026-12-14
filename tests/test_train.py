import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from hu_invoice import train as train_mod
from hu_invoice.config import TrainConfig, load_config
from hu_invoice.prompts import SYSTEM_PROMPT
from hu_invoice.train import (
    Example,
    batch_shape_problems,
    check_leakage_manifest,
    encode,
    encode_all,
    select_rows,
    token_stats,
)

ROOT = Path(__file__).resolve().parents[1]


class CharTokenizer:
    """A chat template that writes <role>content</> per turn; one token per character."""

    def __init__(self, generation_prompt: str = "<assistant>", as_dict: bool = False) -> None:
        self.generation_prompt = generation_prompt
        self.as_dict = as_dict
        self.calls: list[dict[str, Any]] = []

    def apply_chat_template(self, conversation: list[dict[str, str]], **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        text = "".join(f"<{m['role']}>{m['content']}</>" for m in conversation)
        if kwargs.get("add_generation_prompt"):
            text += self.generation_prompt
        ids = [ord(c) for c in text]
        return {"input_ids": ids} if self.as_dict else ids


def _row(i: int, noisy: bool = False, text: str = "SZÁMLA 1") -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": f"train-{i:05d}",
        "text": f"{text} (zajos)" if noisy else text,
        "noise_ops": ["swap"] if noisy else [],
        "invoice": {"invoice_number": f"A-{i}", "total_gross": 1270},
    }
    if noisy:
        row["clean_text"] = text
    return row


def _decode(ids: list[int]) -> str:
    return "".join(map(chr, ids))


# ---------------------------------------------------------------- select_rows


def test_subsets_are_nested_and_seeded() -> None:
    rows = [_row(i) for i in range(50)]
    small = select_rows(rows, 10, include_noisy=True, seed=1)
    large = select_rows(rows, 30, include_noisy=True, seed=1)
    assert large[:10] == small
    assert select_rows(list(reversed(rows)), 10, True, 1) == small  # input order does not matter
    assert select_rows(rows, 10, True, 2) != small
    assert len(select_rows(rows, None, True, 1)) == 50


def test_without_noise_the_same_records_train_on_clean_text() -> None:
    rows = [_row(i, noisy=i % 2 == 0, text=f"SZÁMLA {i}") for i in range(10)]
    noisy = select_rows(rows, 6, include_noisy=True, seed=1)
    clean = select_rows(rows, 6, include_noisy=False, seed=1)
    assert [r["id"] for r in clean] == [r["id"] for r in noisy]  # same records, same order
    assert all(r["text"] == f"SZÁMLA {int(r['id'][-5:])}" for r in clean)
    assert any("zajos" in r["text"] for r in noisy)
    assert rows[0]["text"] == "SZÁMLA 0 (zajos)"  # the input rows are not changed


def test_a_noisy_row_without_clean_text_fails_the_clean_ablation() -> None:
    row = _row(1, noisy=True)
    del row["clean_text"]
    with pytest.raises(ValueError, match="no clean_text"):
        select_rows([row], None, include_noisy=False, seed=1)


def test_asking_for_more_rows_than_exist_fails() -> None:
    with pytest.raises(ValueError, match="more than the 3 rows"):
        select_rows([_row(i) for i in range(3)], 4, True, 1)


# ---------------------------------------------------------------- encode


@pytest.mark.parametrize("as_dict", [False, True])
def test_only_the_answer_is_in_the_loss(as_dict: bool) -> None:
    tok = CharTokenizer(as_dict=as_dict)
    ex = encode(tok, _row(7), {"enable_thinking": False})
    prompt = _decode([t for t, m in zip(ex.input_ids, ex.completion_mask, strict=True) if not m])
    answer = _decode([t for t, m in zip(ex.input_ids, ex.completion_mask, strict=True) if m])
    assert prompt.startswith(f"<system>{SYSTEM_PROMPT}</><user>SZÁMLA 1</>")
    assert prompt.endswith("<assistant>")
    # Compact JSON with readable accents, then the end of the turn.
    assert answer == '{"invoice_number": "A-7", "total_gross": 1270}</>'
    assert ex.answer_tokens == len(answer)
    assert all(c["enable_thinking"] is False and c["tokenize"] for c in tok.calls)


def test_a_template_that_renders_the_prompt_differently_is_refused() -> None:
    # The generation prompt differs from the way the answer turn opens.
    with pytest.raises(ValueError, match="renders the prompt differently"):
        encode(CharTokenizer(generation_prompt="<model>"), _row(1), {})


def test_an_answer_without_tokens_is_refused() -> None:
    class Swallow(CharTokenizer):
        def apply_chat_template(self, conversation: list[dict[str, str]], **kwargs: Any) -> Any:
            return [1, 2, 3]

    with pytest.raises(ValueError, match="adds no tokens"):
        encode(Swallow(), _row(1), {})


def test_overlong_rows_are_left_out_not_cut() -> None:
    rows = [_row(1), _row(2, text="x" * 500), _row(3)]
    encoded = encode_all(CharTokenizer(), rows, {}, max_seq_length=len(SYSTEM_PROMPT) + 200)
    assert encoded.too_long == ["train-00002"]
    assert len(encoded.examples) == 2


def test_token_stats() -> None:
    examples = [Example([1] * n, [0] * (n - 2) + [1, 1]) for n in (10, 20, 30, 40)]
    assert token_stats(examples) == {
        "sequences": 4,
        "tokens": 100,
        "answer_tokens": 8,
        "max_length": 40,
        "p50_length": 30,
        "p99_length": 40,
    }
    assert token_stats([]) == {"sequences": 0}


# ---------------------------------------------------------------- leakage guard


def _manifest(path: Path, train: Path, passed: bool = True, sha: str | None = None) -> Path:
    digest = sha or hashlib.sha256(train.read_bytes()).hexdigest()
    path.write_text(
        json.dumps({"passed": passed, "checked_splits": {"train": {"sha256": digest}}}),
        encoding="utf-8",
    )
    return path


def test_training_needs_a_passed_check_of_this_train_file(tmp_path: Path) -> None:
    train = tmp_path / "train.jsonl"
    train.write_text('{"id": 1}\n', encoding="utf-8")
    manifest = tmp_path / "MANIFEST_leakage.json"
    with pytest.raises(ValueError, match="missing"):
        check_leakage_manifest(manifest, train)
    with pytest.raises(ValueError, match="failed"):
        check_leakage_manifest(_manifest(manifest, train, passed=False), train)
    with pytest.raises(ValueError, match="not the train file"):
        check_leakage_manifest(_manifest(manifest, train, sha="0" * 64), train)
    ok = _manifest(manifest, train)
    assert check_leakage_manifest(ok, train) == hashlib.sha256(train.read_bytes()).hexdigest()
    train.write_text('{"id": 2}\n', encoding="utf-8")  # changed after the check
    with pytest.raises(ValueError, match="not the train file"):
        check_leakage_manifest(ok, train)


def test_git_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    assert train_mod.git_commit() is None or len(train_mod.git_commit() or "") == 40

    def fail(*args: Any, **kwargs: Any) -> None:
        raise subprocess.CalledProcessError(128, "git")

    monkeypatch.setattr(train_mod.subprocess, "run", fail)
    assert train_mod.git_commit() is None


# ---------------------------------------------------------------- CLI


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    train = tmp_path / "train.jsonl"
    train.write_text(
        "".join(json.dumps(_row(i), ensure_ascii=False) + "\n" for i in range(20)),
        encoding="utf-8",
    )
    manifest = _manifest(tmp_path / "MANIFEST_leakage.json", train)
    config = tmp_path / "train.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "seed": 3,
                "base_model": "org/model",
                "student_config": "configs/students/qwen3.5-2b.yaml",
                "load_in_4bit": False,
                "train_data": train.as_posix(),
                "train_size": 8,
                "leakage_manifest": manifest.as_posix(),
            }
        ),
        encoding="utf-8",
    )
    seen: dict[str, Any] = {}

    def fake_fit(
        cfg: TrainConfig, rows: list[Any], run_dir: Path, resume: bool = False
    ) -> dict[str, Any]:
        if seen.get("interrupt"):
            raise RuntimeError("preempted")
        seen.update(cfg=cfg, rows=rows, run_dir=run_dir, resume=resume)
        return {"runtime_s": 1.0, "merged_model": "m", "steps": 1}

    monkeypatch.setattr(train_mod, "_fit", fake_fit)
    return {"config": config, "results": tmp_path / "results", "seen": seen, "train": train}


def _invoke(setup: dict[str, Any], *extra: str) -> Any:
    return CliRunner().invoke(
        train_mod.app,
        [
            "train",
            "--config",
            str(setup["config"]),
            "--run-id",
            "r1",
            "--results",
            str(setup["results"]),
            *extra,
        ],
    )


def test_train_writes_config_and_log(setup: dict[str, Any]) -> None:
    result = _invoke(setup, "--seed", "9")
    assert result.exit_code == 0, result.output
    run_dir = setup["results"] / "r1"
    saved = yaml.safe_load((run_dir / "train_config.yaml").read_text(encoding="utf-8"))
    assert saved["seed"] == 9
    assert len(setup["seen"]["rows"]) == 8
    log = json.loads((run_dir / "train_log.json").read_text(encoding="utf-8"))
    assert log["seed"] == 9
    assert log["base_model"] == "org/model"
    assert log["train_sha256"] == hashlib.sha256(setup["train"].read_bytes()).hexdigest()
    assert log["steps"] == 1


def test_a_finished_run_is_not_overwritten(setup: dict[str, Any]) -> None:
    assert _invoke(setup).exit_code == 0
    result = _invoke(setup)
    assert result.exit_code != 0
    assert "already holds" in result.output


def _set_config(setup: dict[str, Any], **changes: Any) -> None:
    cfg = yaml.safe_load(setup["config"].read_text(encoding="utf-8"))
    setup["config"].write_text(yaml.safe_dump(cfg | changes), encoding="utf-8")


def test_a_fixed_data_seed_keeps_the_subset_across_training_seeds(setup: dict[str, Any]) -> None:
    _set_config(setup, data_seed=5)
    assert _invoke(setup, "--seed", "1").exit_code == 0
    first = [r["id"] for r in setup["seen"]["rows"]]
    (setup["results"] / "r1" / "train_log.json").unlink()
    assert _invoke(setup, "--seed", "2").exit_code == 0
    assert [r["id"] for r in setup["seen"]["rows"]] == first
    assert setup["seen"]["cfg"].seed == 2


def test_resume_continues_an_interrupted_run_with_the_same_config(setup: dict[str, Any]) -> None:
    assert "checkpoint_steps" in _invoke(setup, "--resume").output
    _set_config(setup, checkpoint_steps=10)
    assert "same config" in _invoke(setup, "--resume").output  # nothing to resume yet
    setup["seen"]["interrupt"] = True
    assert _invoke(setup).exit_code != 0
    setup["seen"]["interrupt"] = False
    assert "same config" in _invoke(setup, "--resume", "--seed", "4").output
    result = _invoke(setup, "--resume")
    assert result.exit_code == 0, result.output
    assert setup["seen"]["resume"] is True


def test_batch_shape_problems() -> None:
    cfg = TrainConfig.model_validate(
        {"seed": 1, "base_model": "m", "student_config": "s.yaml", "load_in_4bit": False}
    )
    ok = {
        "train_rows": 100,
        "per_device_batch_size": 1,
        "gradient_accumulation_steps": 16,
        "packing": False,
        "padding_free": True,
    }
    assert batch_shape_problems(ok, 100, cfg) == []
    packed = ok | {"train_rows": 57, "packing": True, "gradient_accumulation_steps": 9}
    assert batch_shape_problems(packed, 100, cfg) == [
        "57 train rows for 100 documents",
        "packing is on",
        "gradient_accumulation_steps is 9, not 16",
    ]


def test_train_refuses_without_a_leakage_check(setup: dict[str, Any]) -> None:
    setup["train"].write_text('{"id": "changed"}\n', encoding="utf-8")
    result = _invoke(setup)
    assert result.exit_code != 0
    assert setup["seen"] == {}


@pytest.mark.parametrize("path", sorted((ROOT / "configs" / "train").glob("*.yaml")), ids=str)
def test_train_configs_load(path: Path) -> None:
    cfg = load_config(path, TrainConfig)
    assert (ROOT / cfg.student_config).exists()


def test_export_converts_and_writes_a_serving_config(
    setup: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    merged = tmp_path / "artifacts" / "r1" / "merged"
    merged.mkdir(parents=True)

    def fake_fit(
        cfg: TrainConfig, rows: list[Any], run_dir: Path, resume: bool = False
    ) -> dict[str, Any]:
        return {"runtime_s": 1.0, "merged_model": merged.as_posix()}

    monkeypatch.setattr(train_mod, "_fit", fake_fit)
    assert _invoke(setup).exit_code == 0
    commands: list[list[str]] = []

    def fake_run(command: list[str], check: bool, env: dict[str, str]) -> None:
        commands.append(command)
        assert env["PYTHONPATH"].endswith("gguf-py")
        Path(command[command.index("--outfile") + 1]).write_bytes(b"GGUF")

    monkeypatch.setattr(train_mod.subprocess, "run", fake_run)
    result = CliRunner().invoke(
        train_mod.app, ["export-gguf", "--run-id", "r1", "--results", str(setup["results"])]
    )
    assert result.exit_code == 0, result.output
    assert commands[0][1].endswith("convert_hf_to_gguf.py")
    assert commands[0][commands[0].index("--outtype") + 1] == "q8_0"
    run_dir = setup["results"] / "r1"
    serve = yaml.safe_load((run_dir / "serve.yaml").read_text(encoding="utf-8"))
    student = yaml.safe_load((ROOT / "configs/students/qwen3.5-2b.yaml").read_text("utf-8"))
    sha = hashlib.sha256(b"GGUF").hexdigest()
    assert serve == {
        **student,
        "name": "r1",
        "model": "r1",
        "cache_salt": f"gguf={sha} server_args=",
    }
    export = json.loads((run_dir / "export.json").read_text(encoding="utf-8"))
    assert export["gguf"].endswith("r1-Q8_0.gguf")
    assert export["sha256"] == hashlib.sha256(b"GGUF").hexdigest()
    assert export["server_args"] == []
