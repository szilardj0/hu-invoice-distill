"""Benchmark arithmetic (SPEC §9): latency percentiles, throughput, cost and energy per 1,000.

Pure functions only; the timing runs live in scripts/benchmark_latency.py.
"""

import math
import random
from collections.abc import Sequence
from decimal import Decimal


def percentile(values: Sequence[float], q: float) -> float:
    """The q-th percentile (0-100) with linear interpolation between closest ranks.

    Same definition as numpy's default ("linear"): position (n - 1) * q / 100.
    """
    if not values:
        raise ValueError("percentile of no values")
    if not 0 <= q <= 100:
        raise ValueError(f"q must be in [0, 100], got {q}")
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q / 100
    low, high = math.floor(pos), math.ceil(pos)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def latency_summary(latencies_s: Sequence[float]) -> dict[str, float]:
    """n, mean, p50, p95 and max of per-request latencies, in seconds."""
    return {
        "n": len(latencies_s),
        "mean_s": sum(latencies_s) / len(latencies_s),
        "p50_s": percentile(latencies_s, 50),
        "p95_s": percentile(latencies_s, 95),
        "max_s": max(latencies_s),
    }


def throughput(n_requests: int, wall_s: float) -> float:
    """Completed requests per second over a run's wall-clock time."""
    if wall_s <= 0:
        raise ValueError("wall time must be positive")
    return n_requests / wall_s


def api_cost_per_1k(
    mean_prompt_tokens: float,
    mean_completion_tokens: float,
    usd_per_m_input: Decimal,
    usd_per_m_output: Decimal,
) -> Decimal:
    """USD per 1,000 requests at a per-million-token list price."""
    per_request = (
        Decimal(str(mean_prompt_tokens)) * usd_per_m_input
        + Decimal(str(mean_completion_tokens)) * usd_per_m_output
    ) / Decimal(1_000_000)
    return per_request * 1000


def gpu_cost_per_1k(usd_per_hour: Decimal, requests_per_s: float) -> Decimal:
    """USD per 1,000 requests on a rented GPU kept busy at the measured throughput."""
    if requests_per_s <= 0:
        raise ValueError("throughput must be positive")
    seconds = Decimal(1000) / Decimal(str(requests_per_s))
    return usd_per_hour * seconds / Decimal(3600)


def energy_wh_per_1k(mean_watts: float, wall_s: float, n_requests: int) -> float:
    """Wh per 1,000 requests from mean power over a run that served n requests."""
    if n_requests <= 0:
        raise ValueError("need at least one request")
    return mean_watts * wall_s / 3600 / n_requests * 1000


def subset_ids(ids: Sequence[str], n: int, seed: int) -> list[str]:
    """A seeded sample of n ids, kept in their original order (all ids when n >= len)."""
    if n >= len(ids):
        return list(ids)
    chosen = set(random.Random(f"bench-subset:{seed}").sample(list(ids), n))
    return [i for i in ids if i in chosen]
