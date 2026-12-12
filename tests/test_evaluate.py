"""Metrics, checked on hand-computed cases (a metrics bug invalidates every result).

The gold invoice is conftest.make_invoice_data(): 20 scalar fields, 2 of them null
(buyer.eu_vat_number, buyer.bank_account), and 2 line items x 8 fields = 16 item fields.
"""

import copy
import itertools
import json
import random
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from hu_invoice.evaluate import (
    INVALID,
    SCALAR_FIELDS,
    canonical,
    evaluate,
    max_weight_assignment,
    parse_output,
    score_one,
    summarize,
)
from tests.conftest import make_invoice_data


def gold() -> dict[str, Any]:
    return make_invoice_data()


def out(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False)


def metrics_for(pred: Any) -> dict[str, Any]:
    raw = pred if isinstance(pred, str) or pred is None else out(pred)
    return summarize([score_one(gold(), raw)])


# ---------------------------------------------------------------- canonical values


@pytest.mark.parametrize(
    ("kind", "a", "b", "equal"),
    [
        ("money", 90600, 90600.0, True),
        ("money", 90600, "90600", True),
        ("money", 1234.5, 1234.50, True),
        ("money", -1500, 1500, False),
        ("money", 90600, 90601, False),
        ("date", "2026-03-02", "2026-03-02", True),
        ("date", "2026-03-02", "2026-03-03", False),
        ("code", "27", " 27 ", True),
        ("code", "27", "27%", False),
        ("id", "12345676-2-41", "12345676 2 41", True),
        ("id", "HU12345676", "hu12345676", True),
        ("id", "11773009-12345676", "1177300912345676", True),
        ("id", "12345676-2-41", "12345676-2-42", False),
        ("text", "Példa Szoftver Kft.", "PÉLDA  szoftver kft.", True),
        ("text", "Példa Szoftver Kft.", "Pelda Szoftver Kft.", False),
    ],
)
def test_canonical_comparison(kind: Any, a: Any, b: Any, equal: bool) -> None:
    assert (canonical(kind, a) == canonical(kind, b)) is equal


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("money", True),
        ("money", "1 234,5"),
        ("money", "abc"),
        ("money", float("nan")),
        ("money", float("inf")),
        ("money", "Infinity"),
        ("money", [1]),
        ("date", "2026.03.02."),
        ("date", "2026-02-30"),
        ("date", "20260302"),
        ("date", 20260302),
        ("text", 42),
    ],
)
def test_unreadable_values_are_invalid(kind: Any, value: Any) -> None:
    assert canonical(kind, value) is INVALID


def test_invalid_equals_nothing_and_null_is_null() -> None:
    assert INVALID != INVALID
    assert canonical("money", "x") != canonical("money", "x")
    assert canonical("text", None) is None
    assert canonical("date", "2026-03-02") == date(2026, 3, 2)
    assert canonical("money", "1e2") == Decimal(100)


# ---------------------------------------------------------------- parsing


def test_parse_output_cases() -> None:
    assert parse_output(None).error == "no output"
    assert parse_output("Here you go: {").error is not None
    assert parse_output("[1, 2]").error == "not a JSON object"
    fenced = parse_output("```json\n" + out(gold()) + "\n```")
    assert fenced.invoice is not None
    invalid = parse_output(out({**gold(), "currency": "HUFF"}))
    assert invalid.data is not None and invalid.invoice is None
    assert invalid.error is not None and invalid.error.startswith("schema")


# ---------------------------------------------------------------- one invoice, by hand


def test_perfect_prediction() -> None:
    m = metrics_for(gold())
    assert m["json_validity"] == 1.0
    assert m["field_accuracy"] == 1.0
    assert m["line_items"] == {"precision": 1.0, "recall": 1.0, "f1": 1.0, "count_exact": 1.0}
    assert m["fully_correct"] == 1.0
    assert m["consistency"] == 1.0
    assert m["hallucination_rate"] == 0.0  # 0 of 2 gold-null fields filled


def test_unparseable_output_scores_nothing() -> None:
    m = metrics_for("Sajnálom, nem tudom.")
    assert m["parse_rate"] == 0.0
    assert m["field_accuracy"] == 0.0  # gold-null fields are not "correct" by accident
    # tp 0, no predicted items, 16 gold item fields
    assert m["line_items"] == {"precision": None, "recall": 0.0, "f1": 0.0, "count_exact": 0.0}
    assert m["fully_correct"] == 0.0
    assert m["hallucination_rate"] is None  # nothing was predicted


def test_one_wrong_total() -> None:
    m = metrics_for({**gold(), "total_gross": 90700})  # beyond the 1 HUF per line tolerance
    assert m["json_validity"] == 1.0
    assert m["field_accuracy"] == 19 / 20
    assert m["per_field"]["total_gross"] == 0.0
    assert m["fully_correct"] == 0.0
    assert m["consistency"] == 0.0  # net + VAT != gross


def test_filled_null_field_is_a_hallucination() -> None:
    pred = gold()
    pred["buyer"]["bank_account"] = "11773009-12345676"
    m = metrics_for(pred)
    assert m["field_accuracy"] == 19 / 20
    assert m["hallucination_rate"] == 1 / 2


def test_schema_invalid_output_is_still_scored_by_field() -> None:
    pred = gold()
    pred["line_items"][0]["vat_rate"] = "27%"
    m = metrics_for(pred)
    assert m["parse_rate"] == 1.0
    assert m["json_validity"] == 0.0
    assert m["consistency"] == 0.0
    assert m["field_accuracy"] == 1.0
    # 15 of 16 item fields right, as many predicted as gold: P = R = F1 = 15/16
    assert m["line_items"]["f1"] == 0.9375
    assert m["per_item_field"]["vat_rate"] == 0.5
    assert m["fully_correct"] == 0.0


def test_missing_key_counts_as_null() -> None:
    pred = gold()
    del pred["buyer"]["bank_account"]  # gold is null: right value, invalid schema
    m = metrics_for(pred)
    assert m["field_accuracy"] == 1.0
    assert m["json_validity"] == 0.0


def test_formatting_differences_do_not_count() -> None:
    pred = gold()
    pred["seller"]["tax_number"] = "12345676 2 41"
    pred["seller"]["name"] = "PÉLDA SZOFTVER KFT."
    pred["total_net"] = 80000.0
    m = metrics_for(pred)
    assert m["field_accuracy"] == 1.0


def test_item_order_does_not_matter() -> None:
    pred = gold()
    pred["line_items"].reverse()
    assert metrics_for(pred)["fully_correct"] == 1.0


def test_missed_line_item() -> None:
    pred = gold()
    pred["line_items"] = pred["line_items"][1:]
    li = metrics_for(pred)["line_items"]
    # tp 8; predicted 8 slots, gold 16: P 1, R 0.5, F1 2*8/(8+16)
    assert li == {"precision": 1.0, "recall": 0.5, "f1": 0.6667, "count_exact": 0.0}


def test_extra_line_item() -> None:
    pred = gold()
    pred["line_items"].append({**pred["line_items"][0], "description": "Kitalált tétel"})
    li = metrics_for(pred)["line_items"]
    # tp 16; predicted 24 slots, gold 16: P 2/3, R 1, F1 32/40
    assert li == {"precision": 0.6667, "recall": 1.0, "f1": 0.8, "count_exact": 0.0}


def test_repeated_descriptions_pair_by_their_values() -> None:
    g = gold()
    g["line_items"][1]["description"] = g["line_items"][0]["description"]
    pred = copy.deepcopy(g)
    pred["line_items"].reverse()
    s = score_one(g, out(pred))
    assert s.items_fully_correct == 2


def test_non_dict_items_and_non_list_items() -> None:
    pred = {**gold(), "line_items": ["x", gold()["line_items"][0]]}
    s = score_one(gold(), out(pred))
    assert (s.pred_items, s.item_fields_correct) == (2, 8)
    s = score_one(gold(), out({**gold(), "line_items": "none"}))
    assert (s.pred_items, s.item_fields_correct) == (0, 0)


# ---------------------------------------------------------------- assignment


def _brute(weights: list[list[float]]) -> float:
    n, m = len(weights), len(weights[0])
    if n <= m:
        return max(
            sum(weights[i][p[i]] for i in range(n)) for p in itertools.permutations(range(m), n)
        )
    return max(sum(weights[p[j]][j] for j in range(m)) for p in itertools.permutations(range(n), m))


@pytest.mark.parametrize("shape", [(1, 1), (3, 3), (4, 2), (2, 5), (5, 5)])
def test_assignment_is_optimal(shape: tuple[int, int]) -> None:
    rng = random.Random(str(shape))
    for _ in range(20):
        w = [[rng.random() * 2 for _ in range(shape[1])] for _ in range(shape[0])]
        pairs = max_weight_assignment(w)
        assert len(pairs) == min(shape)
        assert len({i for i, _ in pairs}) == len({j for _, j in pairs}) == len(pairs)
        assert sum(w[i][j] for i, j in pairs) == pytest.approx(_brute(w))


def test_assignment_of_nothing() -> None:
    assert max_weight_assignment([]) == []
    assert max_weight_assignment([[], []]) == []


# ---------------------------------------------------------------- sets of invoices


def test_summary_micro_averages_over_invoices() -> None:
    m = summarize([score_one(gold(), out(gold())), score_one(gold(), "nem JSON")])
    assert m["n"] == 2
    assert m["field_accuracy"] == 0.5  # 20 of 40
    assert m["fully_correct"] == 0.5
    # tp 16; predicted 16 slots, gold 32: F1 = 32 / 48
    assert m["line_items"]["f1"] == 0.6667
    assert m["per_field"]["seller.name"] == 0.5
    assert set(m["per_field"]) == set(SCALAR_FIELDS)


def _row(i: int, **facts: Any) -> dict[str, Any]:
    return {"id": f"t-{i}", "invoice": gold(), **facts}


def test_evaluate_counts_missing_predictions_and_breaks_down() -> None:
    rows = [
        _row(0, source="template", unseen_layout=True, noise_ops=[]),
        _row(1, source="teacher", unseen_layout=False, noise_ops=["char_swap"]),
    ]
    metrics, scores = evaluate(rows, [{"id": "t-0", "output": out(gold())}])
    assert metrics["missing_predictions"] == 1
    assert scores[1].error == "no output"
    b = metrics["breakdowns"]
    assert b["layout"]["unseen"]["fully_correct"] == 1.0
    assert b["layout"]["seen"]["fully_correct"] == 0.0
    assert b["noise"]["clean"]["n"] == 1
    assert b["source"]["teacher"]["field_accuracy"] == 0.0
    assert b["lines"]["2-4"]["n"] == 2
    assert "scanned" not in b


def test_evaluate_rejects_predictions_for_unknown_ids() -> None:
    with pytest.raises(ValueError, match="not in the gold set"):
        evaluate([_row(0)], [{"id": "other", "output": "{}"}])


def test_handmade_facets() -> None:
    rows = [_row(0, scanned=True, tool="word", category="storno")]
    metrics, _ = evaluate(rows, [{"id": "t-0", "output": out(gold())}])
    assert metrics["breakdowns"]["scanned"]["scanned"]["n"] == 1
    assert metrics["breakdowns"]["tool"]["word"]["n"] == 1
