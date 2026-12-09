"""OCR-style corruption of invoice texts (SPEC §5.2).

Labels stay the ground truth: the student must read "1O 5OO" as 10 500 and "Kovacs" as the
name it is. The ops imitate what PDF text dumps and OCR do to real invoices:

- merge_columns: a column gap collapses to one space ("2   15 000" -> "2 15 000");
- line_break: a long line is broken in two at a space;
- accent_drop: a stretch of lines loses its accents (ő -> o, á -> a);
- char_swap: confusable characters swap (0/O, 1/l, 5/S, 8/B, ő/ö, ű/ü);
- stray_text: a page header/footer or scanner junk line is added; it carries no value-shaped
  data (no dates, amounts or identifiers), so it can't be mistaken for a label.

Every noisy sample gets at least one op; `ops` records which, for the clean-vs-noisy breakdown.
"""

import random
import re
import unicodedata
from dataclasses import dataclass

from hu_invoice.config import NoiseConfig

_CONFUSIONS = {
    "0": "O", "O": "0", "1": "l", "l": "1", "5": "S", "S": "5", "8": "B", "B": "8",
    "ő": "ö", "ö": "ő", "ű": "ü", "ü": "ű", "Ő": "Ö", "Ű": "Ü",
}  # fmt: skip
_STRAY = (
    "1/1. oldal",
    "Oldal: 1 / 1",
    "EREDETI PÉLDÁNY",
    "Másolat",
    "Ez a számla számlázó programmal készült.",
    "- - - - - - - - - - - - - - - -",
    "|  |  |",
    "~",
)
_LONG_LINE = 40
_COLUMN_GAP = re.compile(r"(?<=\S) {2,}(?=\S)")


@dataclass(frozen=True)
class Noised:
    text: str
    ops: tuple[str, ...]


def _strip_accents(s: str) -> str:
    decomposed = unicodedata.normalize("NFD", s)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _merge_columns(lines: list[str], rng: random.Random, rate: float) -> bool:
    changed = False
    for i, line in enumerate(lines):
        if _COLUMN_GAP.search(line) and rng.random() < rate:
            lines[i] = _COLUMN_GAP.sub(" ", line)
            changed = True
    return changed


def _break_lines(lines: list[str], rng: random.Random, rate: float) -> bool:
    changed = False
    i = 0
    while i < len(lines):
        line = lines[i]
        spaces = [j for j, c in enumerate(line) if c == " " and 0 < j < len(line) - 1]
        if len(line) > _LONG_LINE and spaces and rng.random() < rate:
            j = rng.choice(spaces)
            lines[i : i + 1] = [line[:j], line[j + 1 :]]
            changed = True
            i += 1  # don't break the tail again
        i += 1
    return changed


def _drop_accents(lines: list[str], rng: random.Random) -> bool:
    start = rng.randrange(len(lines))
    end = min(len(lines), start + max(1, len(lines) // 3))
    before = lines[start:end]
    lines[start:end] = [_strip_accents(s) for s in before]
    return lines[start:end] != before


def _swap_chars(text: str, rng: random.Random, rate: float, force: bool) -> tuple[str, bool]:
    chars = list(text)
    eligible = [i for i, c in enumerate(chars) if c in _CONFUSIONS]
    picked = [i for i in eligible if rng.random() < rate]
    if not picked and force and eligible:
        picked = [rng.choice(eligible)]
    for i in picked:
        chars[i] = _CONFUSIONS[chars[i]]
    return "".join(chars), bool(picked)


def add_noise(text: str, rng: random.Random, cfg: NoiseConfig) -> Noised:
    """Apply noise ops at the config's rates; at least one op always applies."""
    lines = text.rstrip("\n").split("\n")
    ops: list[str] = []
    if _merge_columns(lines, rng, cfg.merge_columns_rate):
        ops.append("merge_columns")
    if _break_lines(lines, rng, cfg.line_break_rate):
        ops.append("line_break")
    if rng.random() < cfg.accent_drop_rate and _drop_accents(lines, rng):
        ops.append("accent_drop")
    stray = rng.random() < cfg.stray_text_rate
    out, swapped = _swap_chars("\n".join(lines), rng, cfg.char_swap_rate, force=False)
    if swapped:
        ops.append("char_swap")
    if not ops and not stray:  # guarantee a change: a swap if possible, else stray text
        out, swapped = _swap_chars(out, rng, cfg.char_swap_rate, force=True)
        ops += ["char_swap"] if swapped else []
        stray = not swapped
    if stray:
        junk = rng.choice(_STRAY)
        out = f"{junk}\n{out}" if rng.random() < 0.5 else f"{out}\n{junk}"
        ops.append("stray_text")
    return Noised(text=out + "\n", ops=tuple(ops))


def maybe_add_noise(text: str, sample_id: str, cfg: NoiseConfig) -> Noised:
    """Noise for cfg.sample_rate of samples, decided and applied deterministically per sample."""
    rng = random.Random(f"{cfg.seed}:{sample_id}")
    if rng.random() >= cfg.sample_rate:
        return Noised(text=text, ops=())
    return add_noise(text, rng, cfg)
