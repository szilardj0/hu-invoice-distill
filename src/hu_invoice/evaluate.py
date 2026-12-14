"""Metrics for extraction outputs (SPEC §8).

Every prediction is scored field by field against the gold invoice, even when the whole output
fails the schema: a single bad VAT code should not zero out twenty correct fields, while JSON
validity is reported as its own metric. An output that is not a JSON object scores nothing.

Field comparison by kind:
- money: Decimal equality (90600 == 90600.0); a numeric string counts, a bool does not;
- date: the same calendar day, from an ISO "YYYY-MM-DD" string;
- code (enums, VAT rate): exact string;
- id (tax number, EU VAT number, bank account): spaces and hyphens ignored, case-insensitive;
- text: NFC, case-folded, whitespace collapsed; accents count (ő vs ö is an error).
A key missing from a parsed object counts as null.
"""

import json
import math
import random
import re
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from typing import Any, Literal

from pydantic import ValidationError

from hu_invoice.normalize import normalize_text
from hu_invoice.schema import Invoice
from hu_invoice.validators import validate_invoice

Kind = Literal["money", "date", "code", "id", "text"]

_PARTY_FIELDS: dict[str, Kind] = {
    "name": "text",
    "tax_number": "id",
    "eu_vat_number": "id",
    "address": "text",
    "bank_account": "id",
}
SCALAR_FIELDS: dict[str, Kind] = {
    "invoice_number": "text",
    "invoice_type": "code",
    "issue_date": "date",
    "delivery_date": "date",
    "due_date": "date",
    "payment_method": "code",
    "currency": "code",
    "total_net": "money",
    "total_vat": "money",
    "total_gross": "money",
    **{f"seller.{k}": v for k, v in _PARTY_FIELDS.items()},
    **{f"buyer.{k}": v for k, v in _PARTY_FIELDS.items()},
}
ITEM_FIELDS: dict[str, Kind] = {
    "description": "text",
    "quantity": "money",
    "unit": "text",
    "unit_price_net": "money",
    "vat_rate": "code",
    "net_amount": "money",
    "vat_amount": "money",
    "gross_amount": "money",
}


class _Invalid:
    """A value that could not be read as its kind: equal to nothing, not even itself."""

    def __eq__(self, other: object) -> bool:
        return False

    def __hash__(self) -> int:
        return id(self)

    def __repr__(self) -> str:
        return "<invalid>"


INVALID = _Invalid()
_SEPARATORS = re.compile(r"[\s-]")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def canonical(kind: Kind, value: Any) -> Hashable | None:
    """The comparable form of a value; None for null, INVALID when unreadable."""
    if value is None:
        return None
    if kind == "money":
        if isinstance(value, bool) or not isinstance(value, int | float | str):
            return INVALID
        if isinstance(value, float) and not math.isfinite(value):
            return INVALID
        try:
            number = Decimal(str(value).strip())
        except InvalidOperation:
            return INVALID
        return number.normalize() if number.is_finite() else INVALID
    if not isinstance(value, str):
        return INVALID
    if kind == "date":
        if not _ISO_DATE.fullmatch(value.strip()):
            return INVALID
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return INVALID
    if kind == "code":
        return value.strip()
    if kind == "id":
        return _SEPARATORS.sub("", value).upper()
    return normalize_text(value)


def same(kind: Kind, gold: Any, pred: Any) -> bool:
    return canonical(kind, gold) == canonical(kind, pred)


def _strip_fences(raw: str) -> str:
    """Remove a Markdown code fence wrapped around the whole output, if any."""
    text = raw.strip()
    match = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", text, flags=re.DOTALL)
    return match.group(1).strip() if match else text


@dataclass(frozen=True)
class Parsed:
    data: dict[str, Any] | None  # the JSON object, if the output was one
    invoice: Invoice | None  # set when the object also passes the schema
    error: str | None


def parse_output(raw: str | None) -> Parsed:
    if raw is None:
        return Parsed(None, None, "no output")
    try:
        data = json.loads(_strip_fences(raw))
    except json.JSONDecodeError as exc:
        return Parsed(None, None, f"not JSON: {exc.msg}")
    if not isinstance(data, dict):
        return Parsed(None, None, "not a JSON object")
    try:
        return Parsed(data, Invoice.model_validate(data), None)
    except ValidationError as exc:
        return Parsed(data, None, f"schema: {exc.error_count()} errors")


def _get(data: Mapping[str, Any], path: str) -> Any:
    value: Any = data
    for part in path.split("."):
        value = value.get(part) if isinstance(value, Mapping) else None
    return value


# ---------------------------------------------------------------- line-item matching


def max_weight_assignment(weights: Sequence[Sequence[float]]) -> list[tuple[int, int]]:
    """Rows paired with columns so the summed weight is largest (Hungarian algorithm).

    Works on any n x m matrix; min(n, m) pairs are returned, sorted by row.
    """
    n = len(weights)
    m = len(weights[0]) if n else 0
    if n == 0 or m == 0:
        return []
    size = max(n, m)
    top = max(max(row) for row in weights)
    # Square cost matrix to minimise; padding cells cost the same, so they never matter.
    cost = [
        [top - weights[i][j] if i < n and j < m else top for j in range(size)] for i in range(size)
    ]
    # e-maxx formulation with 1-based potentials u (rows), v (columns).
    inf = float("inf")
    u = [0.0] * (size + 1)
    v = [0.0] * (size + 1)
    match_col = [0] * (size + 1)  # match_col[j] = row matched to column j
    way = [0] * (size + 1)
    for i in range(1, size + 1):
        match_col[0] = i
        j0 = 0
        minv = [inf] * (size + 1)
        used = [False] * (size + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = match_col[j0], inf, 0
            for j in range(1, size + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(size + 1):
                if used[j]:
                    u[match_col[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if match_col[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            match_col[j0] = match_col[j1]
            j0 = j1
    pairs = [(match_col[j] - 1, j - 1) for j in range(1, size + 1)]
    return sorted((i, j) for i, j in pairs if i < n and j < m)


def _item_weight(gold: Mapping[str, Any], pred: Mapping[str, Any]) -> float:
    """Description similarity (0-1) plus the share of other fields that agree (0-1).

    Description alone mispairs repeated or OCR-garbled descriptions; the fields break ties.
    """
    g, p = gold.get("description"), pred.get("description")
    sim = (
        SequenceMatcher(None, normalize_text(g), normalize_text(p)).ratio()
        if isinstance(g, str) and isinstance(p, str)
        else 0.0
    )
    others = [k for k in ITEM_FIELDS if k != "description"]
    agree = sum(same(ITEM_FIELDS[k], gold.get(k), pred.get(k)) for k in others)
    return sim + agree / len(others)


# ---------------------------------------------------------------- one invoice


@dataclass
class Score:
    """Everything the summary needs about one prediction."""

    parsed: bool
    json_valid: bool
    consistent: bool
    error: str | None
    fields: dict[str, bool]  # scalar field -> correct
    gold_null: int  # nullable fields (scalar + matched items) that are null in gold
    hallucinated: int  # ... of those, predicted non-null
    gold_items: int
    pred_items: int
    item_fields_correct: int  # over matched item pairs
    items_fully_correct: int
    item_field_hits: dict[str, int] = field(default_factory=dict)  # per item field, matched pairs

    @property
    def fully_correct(self) -> bool:
        return (
            all(self.fields.values())
            and self.gold_items == self.pred_items
            and self.items_fully_correct == self.gold_items
        )


def score_one(gold: Mapping[str, Any], raw: str | None) -> Score:
    """Score one raw model output against a gold invoice (its JSON form)."""
    parsed = parse_output(raw)
    gold_items = [g for g in gold["line_items"]]
    if parsed.data is None:
        return Score(
            parsed=False,
            json_valid=False,
            consistent=False,
            error=parsed.error,
            fields=dict.fromkeys(SCALAR_FIELDS, False),
            gold_null=0,
            hallucinated=0,
            gold_items=len(gold_items),
            pred_items=0,
            item_fields_correct=0,
            items_fully_correct=0,
            item_field_hits=dict.fromkeys(ITEM_FIELDS, 0),
        )
    data = parsed.data
    fields: dict[str, bool] = {}
    gold_null = hallucinated = 0
    for path, kind in SCALAR_FIELDS.items():
        g, p = _get(gold, path), _get(data, path)
        fields[path] = same(kind, g, p)
        if g is None:
            gold_null += 1
            hallucinated += p is not None

    raw_items = data.get("line_items")
    pred_items = (
        [p if isinstance(p, dict) else {} for p in raw_items] if isinstance(raw_items, list) else []
    )
    weights = [[_item_weight(g, p) for p in pred_items] for g in gold_items]
    hits = dict.fromkeys(ITEM_FIELDS, 0)
    correct = fully = 0
    for gi, pi in max_weight_assignment(weights):
        g, p = gold_items[gi], pred_items[pi]
        ok = {k: same(kind, g.get(k), p.get(k)) for k, kind in ITEM_FIELDS.items()}
        for k, hit in ok.items():
            hits[k] += hit
            if g.get(k) is None:
                gold_null += 1
                hallucinated += p.get(k) is not None
        correct += sum(ok.values())
        fully += all(ok.values())

    consistent = parsed.invoice is not None and not validate_invoice(parsed.invoice)
    return Score(
        parsed=True,
        json_valid=parsed.invoice is not None,
        consistent=consistent,
        error=parsed.error,
        fields=fields,
        gold_null=gold_null,
        hallucinated=hallucinated,
        gold_items=len(gold_items),
        pred_items=len(pred_items),
        item_fields_correct=correct,
        items_fully_correct=fully,
        item_field_hits=hits,
    )


# ---------------------------------------------------------------- summaries


def _ratio(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def summarize(scores: Sequence[Score]) -> dict[str, Any]:
    """The SPEC §8 metrics over a set of scored predictions (micro-averaged)."""
    n = len(scores)
    n_fields = len(SCALAR_FIELDS)
    n_item_fields = len(ITEM_FIELDS)
    field_hits = sum(sum(s.fields.values()) for s in scores)
    tp = sum(s.item_fields_correct for s in scores)
    pred_slots = n_item_fields * sum(s.pred_items for s in scores)
    gold_slots = n_item_fields * sum(s.gold_items for s in scores)
    precision, recall = _ratio(tp, pred_slots), _ratio(tp, gold_slots)
    # F1 from the unrounded counts: 2 tp / (pred + gold).
    f1 = _ratio(2 * tp, pred_slots + gold_slots)
    return {
        "n": n,
        "parse_rate": _ratio(sum(s.parsed for s in scores), n),
        "json_validity": _ratio(sum(s.json_valid for s in scores), n),
        "field_accuracy": _ratio(field_hits, n_fields * n),
        "line_items": {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "count_exact": _ratio(sum(s.gold_items == s.pred_items for s in scores), n),
        },
        "fully_correct": _ratio(sum(s.fully_correct for s in scores), n),
        "consistency": _ratio(sum(s.consistent for s in scores), n),
        "hallucination_rate": _ratio(
            sum(s.hallucinated for s in scores), sum(s.gold_null for s in scores)
        ),
        "per_field": {f: _ratio(sum(s.fields[f] for s in scores), n) for f in SCALAR_FIELDS},
        "per_item_field": {
            f: _ratio(sum(s.item_field_hits[f] for s in scores), sum(s.gold_items for s in scores))
            for f in ITEM_FIELDS
        },
    }


# ---------------------------------------------------------------- uncertainty

HEADLINE = ("json_validity", "field_accuracy", "line_items_f1", "fully_correct", "consistency")


def _counts(s: Score) -> tuple[int, ...]:
    """The per-invoice counts whose sums give the headline metrics."""
    return (
        int(s.json_valid),
        sum(s.fields.values()),
        s.item_fields_correct,
        s.pred_items,
        s.gold_items,
        int(s.fully_correct),
        int(s.consistent),
    )


def _headline(totals: Sequence[int], n: int) -> dict[str, float | None]:
    """Headline metrics from summed counts of n invoices, as `summarize` computes them."""
    valid, fields, tp, pred, gold, fully, consistent = totals
    slots = len(ITEM_FIELDS) * (pred + gold)
    return {
        "json_validity": valid / n,
        "field_accuracy": fields / (len(SCALAR_FIELDS) * n),
        "line_items_f1": 2 * tp / slots if slots else None,
        "fully_correct": fully / n,
        "consistency": consistent / n,
    }


def _quantile(values: Sequence[float], q: float) -> float:
    """Linear-interpolation quantile of a non-empty sample (numpy's default method)."""
    ordered = sorted(values)
    pos = q * (len(ordered) - 1)
    low = math.floor(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def _interval(values: Sequence[float], level: float) -> list[float] | None:
    if not values:
        return None
    tail = (1 - level) / 2
    return [round(_quantile(values, tail), 4), round(_quantile(values, 1 - tail), 4)]


def bootstrap_ci(
    scores: Sequence[Score], n_boot: int = 2000, seed: int = 0, level: float = 0.95
) -> dict[str, list[float] | None]:
    """Percentile bootstrap intervals of the headline metrics, resampling invoices.

    The test sets are samples too: 41.5% fully correct on 193 invoices is roughly +-7 points.
    """
    rows = [_counts(s) for s in scores]
    if not rows:
        return dict.fromkeys(HEADLINE)
    rng = random.Random(f"bootstrap:{seed}")
    draws: dict[str, list[float]] = {k: [] for k in HEADLINE}
    for _ in range(n_boot):
        totals = [sum(col) for col in zip(*rng.choices(rows, k=len(rows)), strict=True)]
        for key, value in _headline(totals, len(rows)).items():
            if value is not None:
                draws[key].append(value)
    return {key: _interval(values, level) for key, values in draws.items()}


def mcnemar_exact(only_a: int, only_b: int) -> float:
    """Two-sided exact McNemar test (binomial on the discordant pairs)."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(only_a, only_b) + 1))
    return min(1.0, 2 * tail / (1 << n))


def paired_comparison(
    a: Sequence[Score],
    b: Sequence[Score],
    n_boot: int = 2000,
    seed: int = 0,
    level: float = 0.95,
) -> dict[str, Any]:
    """Model b against model a on the same invoices, in the same order.

    Differences (b - a) and ratios (b / a) of the headline metrics get paired bootstrap
    intervals (the same invoices are resampled for both), so a per-invoice correlation between
    the models does not widen them; fully-correct invoices also get McNemar's exact test.
    """
    if len(a) != len(b) or not a:
        raise ValueError(f"need two non-empty score lists of one length, got {len(a)}, {len(b)}")
    rows_a = [_counts(s) for s in a]
    rows_b = [_counts(s) for s in b]
    n = len(a)

    def metrics(rows: Sequence[tuple[int, ...]], idx: Sequence[int]) -> dict[str, float | None]:
        return _headline([sum(rows[i][c] for i in idx) for c in range(7)], len(idx))

    def diff_ratio(
        ma: Mapping[str, float | None], mb: Mapping[str, float | None]
    ) -> tuple[dict[str, float | None], dict[str, float | None]]:
        diff: dict[str, float | None] = {}
        ratio: dict[str, float | None] = {}
        for key in HEADLINE:
            va, vb = ma[key], mb[key]
            diff[key] = None if va is None or vb is None else vb - va
            ratio[key] = None if va is None or vb is None or va == 0 else vb / va
        return diff, ratio

    everyone = range(n)
    point_a, point_b = metrics(rows_a, everyone), metrics(rows_b, everyone)
    point_diff, point_ratio = diff_ratio(point_a, point_b)
    rng = random.Random(f"paired-bootstrap:{seed}")
    diffs: dict[str, list[float]] = {k: [] for k in HEADLINE}
    ratios: dict[str, list[float]] = {k: [] for k in HEADLINE}
    for _ in range(n_boot):
        idx = rng.choices(range(n), k=n)
        d, r = diff_ratio(metrics(rows_a, idx), metrics(rows_b, idx))
        for key in HEADLINE:
            dv, rv = d[key], r[key]
            if dv is not None:
                diffs[key].append(dv)
            if rv is not None:
                ratios[key].append(rv)

    def rounded(values: Mapping[str, float | None]) -> dict[str, float | None]:
        return {k: None if v is None else round(v, 4) for k, v in values.items()}

    only_a = sum(sa.fully_correct and not sb.fully_correct for sa, sb in zip(a, b, strict=True))
    only_b = sum(sb.fully_correct and not sa.fully_correct for sa, sb in zip(a, b, strict=True))
    return {
        "n": n,
        "a": rounded(point_a),
        "b": rounded(point_b),
        "difference": {
            k: {"estimate": rounded(point_diff)[k], "ci95": _interval(diffs[k], level)}
            for k in HEADLINE
        },
        "ratio": {
            k: {"estimate": rounded(point_ratio)[k], "ci95": _interval(ratios[k], level)}
            for k in HEADLINE
        },
        "fully_correct_only_a": only_a,
        "fully_correct_only_b": only_b,
        "mcnemar_p": round(mcnemar_exact(only_a, only_b), 6),
    }


def line_bucket(n: int) -> str:
    return "1" if n == 1 else "2-4" if n <= 4 else "5-9" if n <= 9 else "10+"


# Breakdown facets (SPEC §8): name -> value for a test row, None when it does not apply.
FACETS: dict[str, Callable[[Mapping[str, Any]], Any]] = {
    "source": lambda r: r.get("source"),
    "family": lambda r: r.get("family"),
    "layout": lambda r: (
        ("unseen" if r["unseen_layout"] else "seen") if "unseen_layout" in r else None
    ),
    "noise": lambda r: ("noisy" if r["noise_ops"] else "clean") if "noise_ops" in r else None,
    "scanned": lambda r: ("scanned" if r["scanned"] else "pdf") if "scanned" in r else None,
    "tool": lambda r: r.get("tool"),
    "category": lambda r: r.get("category"),
    "currency": lambda r: r["invoice"]["currency"],
    "lines": lambda r: line_bucket(len(r["invoice"]["line_items"])),
}


def breakdowns(rows: Sequence[Mapping[str, Any]], scores: Sequence[Score]) -> dict[str, Any]:
    """Summaries per facet value, for the facets the rows have."""
    out: dict[str, Any] = {}
    for name, facet in FACETS.items():
        groups: defaultdict[str, list[Score]] = defaultdict(list)
        for row, s in zip(rows, scores, strict=True):
            value = facet(row)
            if value is not None:
                groups[str(value)].append(s)
        if groups:
            out[name] = {k: summarize(v) for k, v in sorted(groups.items())}
    return out


def evaluate(
    gold_rows: Sequence[Mapping[str, Any]], predictions: Iterable[Mapping[str, Any]]
) -> tuple[dict[str, Any], list[Score]]:
    """Metrics for predictions ({"id", "output"}) on gold rows ({"id", "invoice", ...}).

    A gold row without a prediction counts as a failed output; predictions for unknown ids
    are an error (wrong file).
    """
    by_id = {p["id"]: p.get("output") for p in predictions}
    unknown = sorted(set(by_id) - {r["id"] for r in gold_rows})
    if unknown:
        raise ValueError(f"{len(unknown)} predictions for ids not in the gold set: {unknown[:3]}")
    scores = [score_one(r["invoice"], by_id.get(r["id"])) for r in gold_rows]
    metrics = summarize(scores)
    metrics["ci95"] = bootstrap_ci(scores)
    metrics["missing_predictions"] = sum(r["id"] not in by_id for r in gold_rows)
    metrics["breakdowns"] = breakdowns(gold_rows, scores)
    return metrics, scores
