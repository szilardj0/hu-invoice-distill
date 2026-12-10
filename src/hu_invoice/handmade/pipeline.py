"""The automatic part of the test set: fill cards, export, scan + OCR, spot-check sample, build.

The tools are injected (`export`, `ocr`) so tests run without Edge, Office or Tesseract.
"""

import random
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hu_invoice.config import HandmadeConfig
from hu_invoice.handmade.fill import Exporter, Style, card_context, find_template, make_pdf
from hu_invoice.handmade.store import (
    Paths,
    extract_text,
    item_ids,
    item_state,
    label_fingerprint,
    load_item,
    read_text,
    save_item,
)
from hu_invoice.schema import Invoice

OcrFn = Callable[[Path, random.Random], tuple[str, dict[str, Any]]]
"""(pdf, rng) -> (OCR text, scan parameters used)."""


def is_scanned(cfg: HandmadeConfig, item_id: str) -> bool:
    return random.Random(f"{cfg.seed}:{item_id}:scan").random() < cfg.scan_rate


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def fill_items(
    paths: Paths,
    cfg: HandmadeConfig,
    export: Exporter,
    ocr: OcrFn | None,
    only: set[str] | None = None,
    force: bool = False,
) -> Counter[str]:
    """Fill every card whose layout has a template. Existing PDFs are reused unless `force`;
    scanned items whose OCR is missing (no Tesseract yet) get it on a later run."""
    report: Counter[str] = Counter()
    for item_id in item_ids(paths):
        if only is not None and item_id not in only:
            continue
        item = load_item(paths, item_id)
        spec = cfg.layouts.get(item["layout"] or "")
        if item["source"] != "card" or spec is None:
            report["no_template"] += 1
            continue
        if item.get("excluded"):
            report["excluded"] += 1
            continue
        kind, template = find_template(cfg.templates_dir, spec.template)
        pdf = paths.exports / f"{item_id}.pdf"
        same = (item.get("auto") or {}).get("template") == spec.template
        if force or not pdf.exists() or not same:
            style = Style(spec.number_style, spec.date_style)
            inv = Invoice.model_validate(item["invoice"])
            ctx = card_context(item_id, inv, item["notes"], style)
            make_pdf(kind, template, ctx, paths.root / "work", pdf, export)
            report["exported"] += 1
        _write(paths.source_text(item_id), extract_text(pdf, layout=False))
        scanned = is_scanned(cfg, item_id)
        auto: dict[str, Any] = {
            "template": spec.template,
            "kind": kind,
            "number_style": spec.number_style,
            "date_style": spec.date_style,
            "scan": scanned,
            "scan_params": (item.get("auto") or {}).get("scan_params"),
            "label": label_fingerprint(item["invoice"]),
        }
        if not scanned:
            _write(paths.text(item_id), extract_text(pdf))
            paths.layout_text(item_id).unlink(missing_ok=True)
            auto["scan_params"] = None
        else:
            _write(paths.layout_text(item_id), extract_text(pdf))
            stale = force or not same or read_text(paths, item_id) is None
            if stale and ocr is None:
                paths.text(item_id).unlink(missing_ok=True)
                report["ocr_pending"] += 1
            elif stale and ocr is not None:
                text, params = ocr(pdf, random.Random(f"{cfg.seed}:{item_id}:ocr"))
                _write(paths.text(item_id), text)
                auto["scan_params"] = params
                report["ocr"] += 1
        item["auto"] = auto
        save_item(paths, item)
        report[item_state(paths, item).status] += 1
    return report


def sample_spot_checks(paths: Paths, size: int, seed: int) -> list[str]:
    """Top the spot-check sample up to `size`, drawn from auto items the checker accepted."""
    items = [load_item(paths, i) for i in item_ids(paths)]
    chosen = [it["id"] for it in items if it.get("spot_check")]
    pool = [
        it["id"]
        for it in items
        if it.get("auto") and not it.get("spot_check") and item_state(paths, it).done
    ]
    rng = random.Random(f"{seed}:spot")
    added = rng.sample(pool, min(len(pool), max(0, size - len(chosen))))
    for item_id in added:
        item = load_item(paths, item_id)
        item["spot_check"] = True
        save_item(paths, item)
    return sorted(chosen + added)


def build_rows(paths: Paths, tools: dict[str, str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Test-set rows (done items only) and a manifest with the spot-check outcome."""
    rows: list[dict[str, Any]] = []
    states: Counter[str] = Counter()
    spot: Counter[str] = Counter()
    auto_total = auto_done = 0
    for item_id in item_ids(paths):
        item = load_item(paths, item_id)
        state = item_state(paths, item)
        auto = item.get("auto")
        if auto:
            auto_total += 1
            auto_done += state.done
        if item.get("spot_check"):
            spot["sampled"] += 1
            if state.status == "excluded":
                spot["excluded"] += 1
            elif state.done:
                spot["reviewed"] += 1
                spot["label_changed"] += label_fingerprint(item["invoice"]) != (auto or {}).get(
                    "label"
                )
        if not state.done:
            states[state.status] += 1
            continue
        states["done"] += 1
        rows.append(
            {
                "id": item_id,
                "source": item["source"],
                "layout": item["layout"],
                "tool": auto["kind"] if auto else tools.get(item["layout"] or "", ""),
                "template": auto["template"] if auto else None,
                "scanned": bool(auto and auto["scan"]),
                "category": item["category"],
                "text": read_text(paths, item_id),
                "invoice": Invoice.model_validate(item["invoice"]).model_dump(mode="json"),
            }
        )
    manifest = {
        "items": len(rows),
        "by_source": dict(sorted(Counter(r["source"] for r in rows).items())),
        "scanned": sum(r["scanned"] for r in rows),
        "by_state": dict(sorted(states.items())),
        "auto_keep_rate": round(auto_done / auto_total, 4) if auto_total else None,
        "spot_check": dict(sorted(spot.items())),
    }
    return rows, manifest
