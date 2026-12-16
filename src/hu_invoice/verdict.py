"""Pre-registered verdicts from paired-bootstrap results (one estimate per seed)."""

from collections.abc import Sequence
from typing import Literal

Verdict = Literal["shown", "not_shown", "none"]


def verdict(
    estimates: Sequence[float],
    lower_bounds: Sequence[float],
    threshold: float,
    strict: bool = True,
) -> Verdict:
    """`shown` if every lower bound beats the threshold, `not_shown` if only the mean estimate
    does, `none` otherwise. "Beats" is `>` when `strict`, `>=` otherwise."""
    if not estimates or len(estimates) != len(lower_bounds):
        raise ValueError("need one lower bound per estimate, and at least one")

    def beats(value: float) -> bool:
        return value > threshold if strict else value >= threshold

    if all(beats(low) for low in lower_bounds):
        return "shown"
    if beats(sum(estimates) / len(estimates)):
        return "not_shown"
    return "none"
