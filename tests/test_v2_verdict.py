"""scripts/v2_verdict.py on synthetic comparison and metrics files (hand-computed)."""

import hashlib
import importlib.util
import json
import statistics
from pathlib import Path
from types import ModuleType

import pytest
from typer.testing import CliRunner

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "v2_verdict.py"
SEEDS = (20261215, 20261216, 20261217)
METRICS = ("json_validity", "field_accuracy", "line_items_f1", "fully_correct", "consistency")


@pytest.fixture(scope="module")
def mod() -> ModuleType:
    spec = importlib.util.spec_from_file_location("v2_verdict", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cell(est: float, low: float) -> dict[str, object]:
    return {"estimate": est, "ci95": [low, low + 0.1]}


def write_cmp(
    root: Path,
    cand: str,
    base: str,
    set_name: str,
    diff: dict[str, tuple[float, float]] | None = None,
    ratio: dict[str, tuple[float, float]] | None = None,
) -> None:
    d = {m: cell(*(diff or {}).get(m, (0.0, -0.1))) for m in METRICS}
    r = {m: cell(*(ratio or {}).get(m, (1.0, 0.9))) for m in METRICS}
    body = {"baseline": base, "candidate": cand, "set": set_name, "difference": d, "ratio": r}
    path = root / "comparisons" / f"{cand}__vs__{base}__{set_name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body), encoding="utf-8")


def write_metrics(
    root: Path, run: str, scanned: dict[str, tuple[int, float, float]], vat: float = 0.9
) -> None:
    br = {
        k: {
            "n": n,
            "field_accuracy": fa,
            "line_items": {"f1": f1},
            "hallucination_rate": 0.1,
            "fully_correct": fa / 2,
            "consistency": 0.5,
            "per_item_field": {"vat_rate": vat if k == "scanned" else 1.0},
        }
        for k, (n, fa, f1) in scanned.items()
    }
    top = {
        "json_validity": 1.0,
        "field_accuracy": 0.8,
        "line_items": {"f1": 0.7},
        "fully_correct": 0.3,
        "consistency": 0.6,
        "hallucination_rate": 0.05,
        "per_item_field": {"vat_rate": vat / 2 + 0.5},
        "breakdowns": {"scanned": br},
    }
    path = root / run / "metrics_test_external2.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(top), encoding="utf-8")


def write_error_analysis(
    root: Path, run: str, swaps: tuple[int, int], mism: tuple[int, int]
) -> None:
    """swaps and VAT-line mismatches as (pdf, scanned); 10 invoices and 20 gold lines per group."""

    def group(sw: int, mi: int) -> dict[str, object]:
        cats = {"seller and buyer swapped": sw, "VAT percentage read as an exemption code": mi}
        return {
            "invoices": 10,
            "failed": 5,
            "categories": cats,
            "vat_rate_line_mismatches": mi,
            "gold_lines": 20,
        }

    body = {
        "run": run,
        "counted": 10,
        "failed": 10,
        "categories": {
            "seller and buyer swapped": sum(swaps),
            "VAT percentage read as an exemption code": sum(mism),
        },
        "vat_rate_line_mismatches": sum(mism),
        "gold_lines": 40,
        "by_scanned": {"pdf": group(swaps[0], mism[0]), "scanned": group(swaps[1], mism[1])},
    }
    path = root / "error_analysis" / f"{run}__test_external2.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body), encoding="utf-8")


def populate(
    root: Path,
    mod: ModuleType,
    prim: list[tuple[float, float]],
    rep_v1: list[tuple[float, float]],
    rep_v2: list[tuple[float, float]],
    post_hoc: bool = False,
) -> None:
    for i, seed in enumerate(SEEDS):
        v1, v2 = mod.v1_run(seed), mod.v2_run(seed)
        write_cmp(root, v2, v1, "test_external2", diff={"line_items_f1": prim[i]})
        write_cmp(
            root, v1, "teacher_gptoss120b_v2", "test_external2",
            ratio={"field_accuracy": rep_v1[i]},
        )  # fmt: skip
        write_cmp(
            root, v2, "teacher_gptoss120b_v2", "test_external2",
            ratio={"field_accuracy": rep_v2[i]},
        )  # fmt: skip
        write_metrics(root, v1, {"pdf": (10, 0.9, 0.8), "scanned": (10, 0.7, 0.6)})
        write_metrics(
            root, v2, {"pdf": (10, 0.92, 0.82), "scanned": (10, 0.8 + i / 100, 0.7)}, vat=0.95
        )
        write_error_analysis(root, v1, (i, 4 + i), (0, 10 + i))
        write_error_analysis(root, v2, (i + 2, 2 * i), (0, 1))
        write_cmp(root, v2, v1, "test", diff={"line_items_f1": (0.01 * (i + 1), 0.0)})
        if post_hoc:
            write_cmp(root, v2, v1, "test_handmade", diff={"line_items_f1": (0.02 * (i + 1), 0.0)})
    write_teacher(root)


def write_teacher(root: Path) -> None:
    write_metrics(root, "teacher_gptoss120b_v2", {"pdf": (10, 0.9, 0.8), "scanned": (10, 0.8, 0.7)})
    write_error_analysis(root, "teacher_gptoss120b_v2", (3, 7), (0, 6))


GOOD = [(0.02, 0.001), (0.01, 0.002), (0.03, 0.004)]
REP_OK = [(0.96, 0.95), (0.97, 0.96), (0.98, 0.97)]


def test_primary_shown_and_mean_std(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    report = mod.build(tmp_path, seed=7, config="c.yaml")
    prim = report["primary"]
    assert prim["verdict"] == "shown"
    assert prim["estimate"]["mean"] == pytest.approx(0.02)
    # sample std of 0.02, 0.01, 0.03 is 0.01 (ddof=1)
    assert prim["estimate"]["std"] == pytest.approx(0.01)
    assert prim["ci95_low"]["mean"] == pytest.approx(0.007 / 3)
    assert [e["seed"] for e in prim["per_seed"]] == list(SEEDS)
    assert prim["per_seed"][0]["candidate"] == "qwen3.5-2b_v2_s20261215"
    assert prim["per_seed"][0]["baseline"] == "qwen3.5-2b_s20261215_datefmt"
    assert report["seed"] == 7 and report["config"] == "c.yaml"


def test_primary_not_shown(mod: ModuleType, tmp_path: Path) -> None:
    # Mean estimate 0.025/3 > 0, but one lower bound is below 0.
    prim = [(0.02, 0.001), (0.01, -0.01), (-0.005, -0.02)]
    populate(tmp_path, mod, prim, REP_OK, REP_OK)
    assert mod.build(tmp_path, 0, None)["primary"]["verdict"] == "not_shown"


def test_primary_none_and_zero_mean(mod: ModuleType, tmp_path: Path) -> None:
    prim = [(-0.01, -0.03), (0.0, -0.02), (0.01, -0.01)]  # mean exactly 0: not above 0
    populate(tmp_path, mod, prim, REP_OK, REP_OK)
    assert mod.build(tmp_path, 0, None)["primary"]["verdict"] == "none"


def test_replication_edge_at_095_is_shown(mod: ModuleType, tmp_path: Path) -> None:
    edge = [(0.95, 0.95), (0.96, 0.95), (0.97, 0.95)]
    below = [(0.96, 0.95), (0.96, 0.949), (0.97, 0.95)]
    populate(tmp_path, mod, GOOD, edge, below)
    arms = mod.build(tmp_path, 0, None)["replication"]["arms"]
    assert arms["v1"]["verdict"] == "shown"  # lower bound 0.95 counts (>=)
    assert arms["v2"]["verdict"] == "not_shown"  # one bound 0.949, mean 0.963 >= 0.95
    assert arms["v1"]["strict"] is False


def test_replication_none(mod: ModuleType, tmp_path: Path) -> None:
    bad = [(0.9, 0.85), (0.92, 0.88), (0.94, 0.9)]
    populate(tmp_path, mod, GOOD, bad, REP_OK)
    arms = mod.build(tmp_path, 0, None)["replication"]["arms"]
    assert arms["v1"]["verdict"] == "none"
    assert arms["v2"]["verdict"] == "shown"


def test_secondary_and_breakdown(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    sec = mod.build(tmp_path, 0, None)["secondary"]
    assert set(sec["metrics"]) == {
        "json_validity",
        "field_accuracy",
        "fully_correct",
        "consistency",
    }
    scanned = sec["scanned_breakdown"]["arm_mean_std"]
    # v2 scanned field_accuracy per seed: 0.80, 0.81, 0.82
    cellv = scanned["v2"]["scanned"]["field_accuracy"]
    assert cellv["mean"] == pytest.approx(0.81)
    assert cellv["std"] == pytest.approx(statistics.stdev([0.80, 0.81, 0.82]))
    assert scanned["v1"]["pdf"]["line_items_f1"]["std"] == pytest.approx(0.0)
    run = sec["scanned_breakdown"]["runs"]["qwen3.5-2b_v2_s20261216"]
    assert run["scanned"]["scanned"] == {
        "n": 10,
        "field_accuracy": 0.81,
        "line_items_f1": 0.7,
        "hallucination_rate": 0.1,
        "fully_correct": 0.405,
        "consistency": 0.5,
    }
    assert scanned["v2"]["scanned"]["fully_correct"]["mean"] == pytest.approx(0.405)
    assert scanned["v1"]["pdf"]["hallucination_rate"]["mean"] == pytest.approx(0.1)


def test_absolute_table(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    arms = mod.build(tmp_path, 0, None)["absolute"]["arms"]
    # v1 vat 0.9 -> overall 0.95 for every seed; v2 vat 0.95 -> 0.975; teacher 0.9 -> 0.95
    assert arms["v1"]["mean_std"]["vat_rate_accuracy"]["mean"] == pytest.approx(0.95)
    assert arms["v1"]["mean_std"]["vat_rate_accuracy"]["std"] == pytest.approx(0.0)
    assert arms["v2"]["mean_std"]["vat_rate_accuracy"]["mean"] == pytest.approx(0.975)
    assert arms["v2"]["mean_std"]["line_items_f1"]["mean"] == pytest.approx(0.7)
    assert arms["teacher"]["mean_std"]["fully_correct"] == {"mean": 0.3, "std": None}
    assert set(arms["v1"]["runs"]) == {mod.v1_run(s) for s in SEEDS}


def test_targeted_secondaries(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    arms = mod.build(tmp_path, 0, None)["secondary"]["targeted"]["arms"]
    v1 = arms["v1"]["mean_std"]
    # v1 swaps per seed: pdf 0,1,2; scanned 4,5,6; overall 4,6,8
    assert v1["pdf"]["swaps"] == {"mean": 1.0, "std": pytest.approx(1.0)}
    assert v1["scanned"]["swaps"]["mean"] == pytest.approx(5.0)
    assert v1["overall"]["swaps"]["mean"] == pytest.approx(6.0)
    # v1 scanned VAT mismatches 10, 11, 12 of 20 lines
    assert v1["scanned"]["vat_rate_line_mismatches"]["mean"] == pytest.approx(11.0)
    assert v1["scanned"]["vat_rate_accuracy"]["mean"] == pytest.approx(0.9)
    assert v1["pdf"]["vat_rate_accuracy"]["mean"] == pytest.approx(1.0)
    assert v1["overall"]["gold_lines"]["mean"] == 40
    v2 = arms["v2"]["mean_std"]
    assert v2["scanned"]["vat_rate_line_mismatches"] == {"mean": 1.0, "std": 0.0}
    assert v2["scanned"]["vat_exemption_misreads"]["mean"] == 1.0
    assert v2["scanned"]["vat_rate_accuracy"]["mean"] == pytest.approx(0.95)
    assert v2["pdf"]["swaps"]["mean"] == pytest.approx(3.0)
    teacher = arms["teacher"]["mean_std"]
    assert teacher["scanned"]["swaps"] == {"mean": 7, "std": None}
    assert teacher["overall"]["swaps"]["mean"] == 10
    assert arms["teacher"]["runs"]["teacher_gptoss120b_v2"]["seed"] is None


def test_sampled_error_analysis_rejected(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    path = tmp_path / "error_analysis" / f"{mod.v1_run(SEEDS[0])}__test_external2.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body["counted"] = 3
    path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(mod.InputError, match="sample"):
        mod.build(tmp_path, 0, None)


def test_post_hoc_present_and_absent(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK, post_hoc=True)
    ph = mod.build(tmp_path, 0, None)["post_hoc"]
    assert ph["labelled_post_hoc"] is True
    hm = ph["sets"]["test_handmade"]["metrics"]["line_items_f1"]
    assert hm["estimate"]["mean"] == pytest.approx(0.04)
    assert "test" not in ph["sets"]
    sec = mod.build(tmp_path, 0, None)["secondary"]["synthetic_test"]
    assert sec["metrics"]["line_items_f1"]["estimate"]["mean"] == pytest.approx(0.02)


def test_post_hoc_absent_is_optional(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    ph = mod.build(tmp_path, 0, None)["post_hoc"]
    assert ph["sets"]["test_handmade"] == {"available": False}


def test_missing_synthetic_test_comparison_fails(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    gone = next((tmp_path / "comparisons").glob("*_v2_s20261217__vs__*__test.json"))
    gone.unlink()
    with pytest.raises(mod.MissingFileError, match=r"__test\.json"):
        mod.build(tmp_path, 0, None)


def test_null_ratio_in_secondary_recorded_but_replication_fails(
    mod: ModuleType, tmp_path: Path
) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    v1, v2 = mod.v1_run(SEEDS[0]), mod.v2_run(SEEDS[0])
    path = tmp_path / "comparisons" / f"{v2}__vs__{v1}__test.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body["ratio"]["fully_correct"] = None
    path.write_text(json.dumps(body), encoding="utf-8")
    assert mod.build(tmp_path, 0, None)["primary"]["verdict"] == "shown"
    teacher = tmp_path / "comparisons" / f"{v1}__vs__teacher_gptoss120b_v2__test_external2.json"
    body = json.loads(teacher.read_text(encoding="utf-8"))
    body["ratio"]["field_accuracy"] = None
    teacher.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(mod.InputError, match="null estimate"):
        mod.build(tmp_path, 0, None)
    res = CliRunner().invoke(mod.app, ["--results", str(tmp_path)])
    assert res.exit_code == 1 and "null estimate" in res.output


def test_null_difference_in_table_gives_null_summary(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    v1, v2 = mod.v1_run(SEEDS[1]), mod.v2_run(SEEDS[1])
    path = tmp_path / "comparisons" / f"{v2}__vs__{v1}__test_external2.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    body["difference"]["consistency"] = None
    path.write_text(json.dumps(body), encoding="utf-8")
    cons = mod.build(tmp_path, 0, None)["secondary"]["metrics"]["consistency"]
    assert cons["per_seed"][1]["estimate"] is None
    assert cons["estimate"] == {"mean": None, "std": None}


def test_missing_required_file_names_it(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK)
    gone = (
        tmp_path
        / "comparisons"
        / "qwen3.5-2b_v2_s20261216__vs__qwen3.5-2b_s20261216_datefmt__test_external2.json"
    )
    gone.unlink()
    with pytest.raises(mod.MissingFileError, match=r"qwen3\.5-2b_v2_s20261216__vs__"):
        mod.build(tmp_path, 0, None)


def test_cli_writes_output_with_hashes(mod: ModuleType, tmp_path: Path) -> None:
    populate(tmp_path, mod, GOOD, REP_OK, REP_OK, post_hoc=True)
    out = tmp_path / "verdicts" / "v2.json"
    runner = CliRunner()
    res = runner.invoke(mod.app, ["--results", str(tmp_path), "--config", "x.yaml", "--seed", "3"])
    assert res.exit_code == 0, res.output
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["primary"]["verdict"] == "shown"
    some = next(
        p for p in report["files_read"] if "v2_s20261215__vs__" in p and "test_external2" in p
    )
    assert report["files_read"][some] == hashlib.sha256(Path(some).read_bytes()).hexdigest()
    assert report["seed"] == 3 and report["config"] == "x.yaml"
    assert "not a confidence interval" in report["note"]


def test_cli_missing_file_errors(mod: ModuleType, tmp_path: Path) -> None:
    res = CliRunner().invoke(mod.app, ["--results", str(tmp_path)])
    assert res.exit_code == 1
    assert "required input file not found" in res.output
    assert "test_external2.json" in res.output
