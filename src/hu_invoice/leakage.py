"""Near-duplicate search between test items and training data (SPEC §5.3).

Texts become sets of character n-grams; two texts are near duplicates when the Jaccard
similarity of their sets reaches a threshold. The search is exact: prefix filtering (Bayardo
et al., "Scaling up all pairs similarity search", 2007) only skips pairs that provably fall
below the threshold, so no pair above it is missed, unlike MinHash estimates.
"""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

_SPACE = re.compile(r"\s+")
_EPS = 1e-9  # keeps ceil(0.8 * 5) at 4, not 5, despite float rounding


def shingles(text: str, n: int = 5) -> frozenset[str]:
    """Character n-grams of the lowercased text with whitespace runs collapsed to one space.

    Layout text pads columns with spaces, so collapsing them keeps alignment out of the
    comparison. A text shorter than n is its own single shingle; an empty text has none.
    """
    if n < 1:
        raise ValueError("n must be at least 1")
    norm = _SPACE.sub(" ", text.lower()).strip()
    if len(norm) <= n:
        return frozenset([norm]) if norm else frozenset()
    return frozenset(norm[i : i + n] for i in range(len(norm) - n + 1))


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    """Size of the intersection over size of the union; 0 when both are empty."""
    if not a and not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


def _prefix_length(size: int, threshold: float) -> int:
    """Tokens of a sorted set that must contain a shared token if Jaccard >= threshold.

    J(x, y) >= t implies |x & y| >= t * |x|, so at most |x| - ceil(t|x|) tokens of x can be
    missing from y: one of its first |x| - ceil(t|x|) + 1 tokens (in any fixed global order)
    is shared, and the same holds for y.
    """
    return size - math.ceil(threshold * size - _EPS) + 1


@dataclass(frozen=True)
class Pair:
    query: int  # index into the queries
    match: int  # index into the corpus
    similarity: float


def similar_pairs(
    queries: Sequence[frozenset[str]], corpus: Sequence[frozenset[str]], threshold: float
) -> list[Pair]:
    """Every (query, corpus) pair with Jaccard >= threshold, sorted by similarity, descending."""
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be in (0, 1]")
    # Rare tokens first: prefixes then hold rare tokens, whose posting lists are short.
    freq: Counter[str] = Counter()
    for s in (*queries, *corpus):
        freq.update(s)

    def ordered(s: frozenset[str]) -> list[str]:
        return sorted(s, key=lambda tok: (freq[tok], tok))

    postings: defaultdict[str, list[int]] = defaultdict(list)
    for j, s in enumerate(corpus):
        for tok in ordered(s)[: _prefix_length(len(s), threshold)]:
            postings[tok].append(j)

    pairs = []
    for i, q in enumerate(queries):
        if not q:
            continue
        candidates: set[int] = set()
        for tok in ordered(q)[: _prefix_length(len(q), threshold)]:
            candidates.update(postings.get(tok, ()))
        lo, hi = threshold * len(q) - _EPS, len(q) / threshold + _EPS
        for j in candidates:
            if lo <= len(corpus[j]) <= hi:
                sim = jaccard(q, corpus[j])
                if sim >= threshold - _EPS:
                    pairs.append(Pair(i, j, sim))
    return sorted(pairs, key=lambda p: (-p.similarity, p.query, p.match))


def best_matches(pairs: Sequence[Pair]) -> dict[int, Pair]:
    """The most similar corpus item for each query that has any pair."""
    best: dict[int, Pair] = {}
    for p in pairs:
        if p.query not in best or p.similarity > best[p.query].similarity:
            best[p.query] = p
    return best
