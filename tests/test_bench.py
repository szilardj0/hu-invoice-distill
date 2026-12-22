"""Benchmark arithmetic, checked against hand-computed values."""

from decimal import Decimal

import pytest

from hu_invoice.bench import (
    api_cost_per_1k,
    energy_wh_per_1k,
    gpu_cost_per_1k,
    latency_summary,
    percentile,
    subset_ids,
    throughput,
)


def test_percentile_linear_interpolation() -> None:
    values = [4.0, 1.0, 3.0, 2.0]  # sorted 1, 2, 3, 4
    assert percentile(values, 0) == 1.0
    assert percentile(values, 100) == 4.0
    assert percentile(values, 50) == pytest.approx(2.5)  # pos 1.5
    assert percentile(values, 95) == pytest.approx(3.85)  # pos 2.85 -> 3 + 0.85


def test_percentile_single_value_and_errors() -> None:
    assert percentile([7.0], 95) == 7.0
    with pytest.raises(ValueError):
        percentile([], 50)
    with pytest.raises(ValueError):
        percentile([1.0], 101)


def test_latency_summary() -> None:
    s = latency_summary([1.0, 2.0, 3.0, 4.0, 10.0])
    assert s["n"] == 5
    assert s["mean_s"] == pytest.approx(4.0)
    assert s["p50_s"] == pytest.approx(3.0)
    assert s["p95_s"] == pytest.approx(8.8)  # pos 3.8 -> 4 + 0.8 * 6
    assert s["max_s"] == 10.0


def test_throughput() -> None:
    assert throughput(50, 25.0) == pytest.approx(2.0)
    with pytest.raises(ValueError):
        throughput(1, 0.0)


def test_api_cost_per_1k() -> None:
    # 2,000 input x $0.33/M + 1,500 output x $0.71/M = 0.00066 + 0.001065 = 0.001725 per call
    cost = api_cost_per_1k(2000, 1500, Decimal("0.33"), Decimal("0.71"))
    assert cost == Decimal("1.725")


def test_gpu_cost_per_1k() -> None:
    # $0.18/h at 2 requests/s: 1,000 requests take 500 s = 0.13889 h -> $0.025
    assert gpu_cost_per_1k(Decimal("0.18"), 2.0) == Decimal("0.025")
    with pytest.raises(ValueError):
        gpu_cost_per_1k(Decimal("0.18"), 0.0)


def test_energy_wh_per_1k() -> None:
    # 120 W for 300 s over 100 requests: 10 Wh total -> 100 Wh per 1,000
    assert energy_wh_per_1k(120.0, 300.0, 100) == pytest.approx(100.0)
    with pytest.raises(ValueError):
        energy_wh_per_1k(120.0, 300.0, 0)


def test_subset_ids_is_seeded_and_ordered() -> None:
    ids = [f"hm-{i:03d}" for i in range(1, 21)]
    a = subset_ids(ids, 5, seed=1)
    assert a == subset_ids(ids, 5, seed=1)
    assert len(a) == 5 and a == [i for i in ids if i in set(a)]
    assert subset_ids(ids, 5, seed=2) != a
    assert subset_ids(ids, 50, seed=1) == ids
