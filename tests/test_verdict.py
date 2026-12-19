"""The pre-registered verdict rule, hand-computed."""

import pytest

from hu_invoice.verdict import verdict


def test_verdict_cases() -> None:
    # Every lower bound above 0: shown.
    assert verdict([0.02, 0.01, 0.03], [0.001, 0.002, 0.004], 0) == "shown"
    # Mean estimate above 0 (0.025/3) but one lower bound below: not shown.
    assert verdict([0.02, 0.01, -0.005], [0.001, -0.01, -0.02], 0) == "not_shown"
    # Mean estimate below 0: none.
    assert verdict([-0.01, 0.0, 0.005], [-0.03, -0.02, -0.01], 0) == "none"
    # v1 replication rule: >= 0.95 counts.
    assert verdict([1.013, 1.005, 1.0], [1.002, 0.994, 0.989], 0.95, strict=False) == "shown"
    assert verdict([0.96, 0.94, 0.97], [0.93, 0.90, 0.94], 0.95, strict=False) == "not_shown"


def test_verdict_boundaries() -> None:
    # Equal to the threshold: strict fails, non-strict passes.
    assert verdict([0.5], [0.5], 0.5) == "none"
    assert verdict([0.5], [0.5], 0.5, strict=False) == "shown"
    # Zero mean estimate is not above 0.
    assert verdict([0.01, -0.01], [-0.02, -0.03], 0) == "none"


def test_verdict_rejects_mismatched_input() -> None:
    with pytest.raises(ValueError):
        verdict([], [], 0)
    with pytest.raises(ValueError):
        verdict([0.1, 0.2], [0.1], 0)
