"""Near-duplicate search: hand-computed cases, plus agreement with brute force."""

import random

import pytest

from hu_invoice.leakage import (
    Pair,
    _prefix_length,
    best_matches,
    jaccard,
    shingles,
    similar_pairs,
)


def test_shingles_lowercase_and_collapse_whitespace() -> None:
    # "Ab  \n c" -> "ab c" -> 2-grams "ab", "b ", " c"
    assert shingles("Ab  \n c", 2) == frozenset({"ab", "b ", " c"})


def test_shingles_ignore_column_padding() -> None:
    assert shingles("Nettó     1 000 Ft", 3) == shingles("Nettó 1 000 Ft", 3)


def test_short_and_empty_texts() -> None:
    assert shingles("abc", 5) == frozenset({"abc"})
    assert shingles("abcde", 5) == frozenset({"abcde"})
    assert shingles("  \n ", 5) == frozenset()


def test_shingle_size_must_be_positive() -> None:
    with pytest.raises(ValueError):
        shingles("abc", 0)


def test_jaccard_hand_cases() -> None:
    a, b = frozenset("abc"), frozenset("bcd")
    assert jaccard(a, b) == 2 / 4
    assert jaccard(a, a) == 1.0
    assert jaccard(a, frozenset("xyz")) == 0.0
    assert jaccard(frozenset(), frozenset()) == 0.0


@pytest.mark.parametrize(
    ("size", "threshold", "expected"),
    [(5, 0.8, 2), (10, 0.8, 3), (3, 0.5, 2), (1, 1.0, 1), (4, 1.0, 1)],
)
def test_prefix_length(size: int, threshold: float, expected: int) -> None:
    # size - ceil(threshold * size) + 1; 0.8 * 5 must count as 4 despite float rounding
    assert _prefix_length(size, threshold) == expected


def test_pair_exactly_at_threshold_is_found() -> None:
    q, c = frozenset("abcd"), frozenset("abcde")  # 4 / 5 = 0.8
    assert similar_pairs([q], [c], 0.8) == [Pair(0, 0, 0.8)]
    assert similar_pairs([q], [c], 0.81) == []


def test_identical_texts_with_rare_tokens_elsewhere_are_found() -> None:
    # The shared tokens are the most frequent ones overall, so they sort last; the prefix
    # must still reach a shared token.
    common = frozenset(f"t{i}" for i in range(10))
    corpus = [common | {f"u{k}"} for k in range(5)]
    pairs = similar_pairs([common], corpus, 0.9)
    assert {p.match for p in pairs} == set(range(5))
    assert all(p.similarity == pytest.approx(10 / 11) for p in pairs)


def test_empty_query_matches_nothing() -> None:
    assert similar_pairs([frozenset()], [frozenset("ab")], 0.5) == []


@pytest.mark.parametrize("threshold", [0.0, -0.1, 1.5])
def test_threshold_must_be_in_range(threshold: float) -> None:
    with pytest.raises(ValueError):
        similar_pairs([frozenset("a")], [frozenset("a")], threshold)


@pytest.mark.parametrize("threshold", [0.3, 0.5, 0.8, 1.0])
def test_agrees_with_brute_force(threshold: float) -> None:
    rng = random.Random(threshold)
    vocab = [f"w{i}" for i in range(40)]

    def rand_set() -> frozenset[str]:
        return frozenset(rng.sample(vocab, rng.randint(1, 15)))

    queries = [rand_set() for _ in range(40)]
    corpus = [rand_set() for _ in range(60)]
    corpus += [frozenset(q) for q in queries[:5]]  # guaranteed matches at 1.0
    expected = {
        (i, j)
        for i, q in enumerate(queries)
        for j, c in enumerate(corpus)
        if jaccard(q, c) >= threshold - 1e-9
    }
    found = similar_pairs(queries, corpus, threshold)
    assert {(p.query, p.match) for p in found} == expected
    sims = [p.similarity for p in found]
    assert sims == sorted(sims, reverse=True)


def test_best_matches_keeps_the_most_similar() -> None:
    pairs = [Pair(0, 1, 0.6), Pair(0, 2, 0.9), Pair(1, 0, 0.7), Pair(0, 3, 0.8)]
    assert best_matches(pairs) == {0: Pair(0, 2, 0.9), 1: Pair(1, 0, 0.7)}
