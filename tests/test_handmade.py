"""Hand-made test set tooling: cards, extraction, checker, review server, CLI."""

import json
import threading
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from hu_invoice.config import GenerationConfig, HandmadeConfig, load_config
from hu_invoice.generator.records import GeneratedRecord
from hu_invoice.generator.render import render
from hu_invoice.handmade import cli
from hu_invoice.handmade.cards import card_html, make_cards, select_records
from hu_invoice.handmade.fill import find_template
from hu_invoice.handmade.server import make_handler
from hu_invoice.handmade.store import (
    Paths,
    add_check,
    check_item,
    extract_all,
    extract_text,
    new_item,
    save_item,
    valid_checks,
)
from hu_invoice.schema import Invoice
from tests.test_teacher_render import GOOD_EMAIL

ROOT = Path(__file__).parents[1]
runner = CliRunner()


@pytest.fixture(scope="module")
def configs() -> tuple[HandmadeConfig, GenerationConfig]:
    cfg = load_config(ROOT / "configs/handmade.yaml", HandmadeConfig)
    small = cfg.model_copy(
        update={"quotas": {"storno": 2, "foreign_currency": 2, "domestic_normal": 4}}
    )
    return small, load_config(ROOT / "configs/generation.yaml", GenerationConfig)


def _item(invoice_data: dict[str, Any]) -> dict[str, Any]:
    item = new_item("hm-001", "card", "L01")
    item["invoice"] = invoice_data
    return item


# ---------------------------------------------------------------- cards


def test_shipped_config_makes_200_cards_in_20_layouts() -> None:
    cfg = load_config(ROOT / "configs/handmade.yaml", HandmadeConfig)
    assert sum(cfg.quotas.values()) == 200
    assert cfg.index_offset >= 1_000_000  # far beyond any gen-records N


def test_records_fill_quotas_from_held_out_indices(
    configs: tuple[HandmadeConfig, GenerationConfig],
) -> None:
    cfg, gen = configs
    chosen = select_records(cfg, gen)
    assert Counter(c for c, _ in chosen) == Counter(cfg.quotas)
    assert all(int(r.record_id.split("-")[1]) >= cfg.index_offset for _, r in chosen)
    assert all(len(r.invoice.line_items) <= cfg.max_line_items for _, r in chosen)
    assert all(r.invoice.invoice_type == "storno" for c, r in chosen if c == "storno")


def test_cards_are_deterministic_and_grouped_by_layout(
    configs: tuple[HandmadeConfig, GenerationConfig],
) -> None:
    cfg, gen = configs
    cfg = cfg.model_copy(update={"cards_per_layout": 3})
    cards = make_cards(cfg, gen)
    assert [c.record.record_id for c in cards] == [c.record.record_id for c in make_cards(cfg, gen)]
    assert [c.card_id for c in cards] == [f"hm-{i:03d}" for i in range(1, 9)]
    assert [c.layout for c in cards] == ["L01"] * 3 + ["L02"] * 3 + ["L03"] * 2
    second = make_cards(cfg.model_copy(update={"first_layout": 21}), gen)
    assert [c.layout for c in second] == ["L21"] * 3 + ["L22"] * 3 + ["L23"] * 2


def test_card_shows_values_and_marks_missing_ones(
    configs: tuple[HandmadeConfig, GenerationConfig],
) -> None:
    card = next(c for c in make_cards(*configs) if c.record.invoice.invoice_type == "storno")
    page = card_html(card)
    inv = card.record.invoice
    assert inv.invoice_number in page and inv.seller.name.split()[0] in page
    assert "Sztornó számla" in page
    assert "Az eredeti számla sorszáma" in page  # storno must reference the original
    if inv.buyer.tax_number is None:
        assert "ne írd rá" in page


# ---------------------------------------------------------------- extraction


def _minimal_pdf(lines: list[str]) -> bytes:
    """A one-page PDF with Helvetica text lines (ASCII only), offsets computed exactly."""
    content = "BT /F1 11 Tf 50 750 Td 14 TL " + " ".join(f"({s}) Tj T*" for s in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out


def test_extract_text_from_pdf(tmp_path: Path) -> None:
    path = tmp_path / "hm-001.pdf"
    path.write_bytes(_minimal_pdf(["SZAMLA SZ-2026/00042", "Fizetendo: 90 600 Ft"]))
    text = extract_text(path)
    assert "SZ-2026/00042" in text and "90 600" in text
    assert text.endswith("\n") and "\r" not in text


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1250"])
def test_extract_text_from_txt(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / "hm-001.txt"
    path.write_bytes("Árvíztűrő tükörfúrógép  \r\nVevő: Kovács\r\n".encode(encoding))
    assert extract_text(path) == "Árvíztűrő tükörfúrógép\nVevő: Kovács\n"


def test_extract_all_names_and_new_own_items(tmp_path: Path, invoice_data: dict[str, Any]) -> None:
    paths = Paths(tmp_path)
    save_item(paths, _item(invoice_data))
    paths.exports.mkdir()
    (paths.exports / "hm-001.txt").write_text("szöveg", encoding="utf-8")
    (paths.exports / "own-001.txt").write_text("saját", encoding="utf-8")
    (paths.exports / "hm-999.txt").write_text("x", encoding="utf-8")
    (paths.exports / "szamla.pdf").write_bytes(b"x")
    report = extract_all(paths)
    assert report == {
        "extracted": ["hm-001", "own-001"],
        "new_own": ["own-001"],
        "bad_name": ["szamla.pdf"],
        "unknown": ["hm-999.txt"],
        "auto": [],
    }
    assert paths.text("own-001").read_text(encoding="utf-8") == "saját\n"
    assert paths.item("own-001").exists()


# ---------------------------------------------------------------- checker and review steps


def test_check_states(invoice_data: dict[str, Any]) -> None:
    item = _item(invoice_data)
    assert check_item(item, None).status == "no_text"
    assert check_item(new_item("own-001", "own"), GOOD_EMAIL).status == "needs_label"
    assert check_item(item, GOOD_EMAIL).status == "ok"
    missing = check_item(item, GOOD_EMAIL.replace("SZ-2026/00042", "SZ-2026/00043"))
    assert missing.status == "problems"
    assert missing.problems[0]["field"] == "invoice_number"
    assert "SZ-2026/00042" in missing.problems[0]["message"]
    extra = check_item(item, GOOD_EMAIL + "Nyomtatva: 2026.03.05.\n")
    assert extra.status == "warnings"
    assert "2026.03.05." in extra.warnings[0]["message"]


def test_invalid_label_is_a_problem(invoice_data: dict[str, Any]) -> None:
    invoice_data["total_net"] = "sok"
    result = check_item(_item(invoice_data), GOOD_EMAIL)
    assert result.status == "problems"
    assert result.problems[0]["field"] == "total_net"
    assert result.problems[0]["message"].startswith("Számot várok")


def test_two_checks_needed_and_edits_reset_them(invoice_data: dict[str, Any]) -> None:
    item = _item(invoice_data)
    assert valid_checks(item, GOOD_EMAIL) == 0
    assert add_check(item, GOOD_EMAIL, date(2026, 12, 10)) == 1
    assert add_check(item, GOOD_EMAIL, date(2026, 12, 11)) == 2
    assert add_check(item, GOOD_EMAIL, date(2026, 12, 12)) == 2  # no third step
    assert valid_checks(item, GOOD_EMAIL) == 2
    item["invoice"]["due_date"] = "2026-03-11"
    assert valid_checks(item, GOOD_EMAIL) == 0  # the label changed: check again
    assert valid_checks(_item(invoice_data), GOOD_EMAIL + " ") == 0


# ---------------------------------------------------------------- review server


@pytest.fixture
def server(tmp_path: Path, invoice_data: dict[str, Any]) -> Any:
    from http.server import ThreadingHTTPServer

    paths = Paths(tmp_path)
    save_item(paths, _item(invoice_data))
    paths.texts.mkdir()
    paths.text("hm-001").write_text(GOOD_EMAIL, encoding="utf-8")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(paths, lambda: date(2026, 12, 10)))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", paths
    httpd.shutdown()
    httpd.server_close()


def test_review_server_flow(server: Any, invoice_data: dict[str, Any]) -> None:
    base, _ = server
    assert "Kézi teszthalmaz" in httpx.get(base + "/").text
    assert httpx.get(base + "/api/items").json() == [
        {
            "id": "hm-001",
            "source": "card",
            "layout": "L01",
            "status": "ok",
            "checks": 0,
            "required": 2,
            "done": False,
        }
    ]
    detail = httpx.get(base + "/api/items/hm-001").json()
    assert detail["text"] == GOOD_EMAIL and detail["check"]["status"] == "ok"

    # A broken edit is stored as typed and blocks the review step.
    broken = {**invoice_data, "invoice_number": "X-1"}
    put = httpx.put(base + "/api/items/hm-001", json={"invoice": broken, "comment": "javítás"})
    assert put.json()["check"]["status"] == "problems"
    assert httpx.post(base + "/api/items/hm-001/check").status_code == 409

    # Numbers typed as strings are stored canonically once the label is valid.
    fixed = {**invoice_data, "total_net": "80000"}
    stored = httpx.put(base + "/api/items/hm-001", json={"invoice": fixed}).json()["item"]
    assert stored["invoice"]["total_net"] == 80000 and stored["comment"] == "javítás"
    assert httpx.post(base + "/api/items/hm-001/check").json()["checks"] == 1
    assert httpx.post(base + "/api/items/hm-001/check").json()["checks"] == 2


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/items/hm-002"),
        ("GET", "/nope"),
        ("PUT", "/api/items/../x"),
        ("POST", "/api/items/hm-001"),
        ("POST", "/api/items/hm-001/other"),
    ],
)
def test_review_server_rejects_unknown_paths(server: Any, method: str, path: str) -> None:
    base, _ = server
    assert httpx.request(method, base + path, json={}).status_code == 404


def test_review_server_rejects_bad_json(server: Any) -> None:
    base, _ = server
    response = httpx.put(base + "/api/items/hm-001", content=b"{nem json")
    assert response.status_code == 400


# ---------------------------------------------------------------- CLI


def test_cli_cards_extract_build(tmp_path: Path, configs: Any) -> None:
    small, _ = configs
    config = tmp_path / "handmade.yaml"
    data = small.model_dump(mode="json")
    data["generation_config"] = str(ROOT / "configs/generation.yaml")
    config.write_text(json.dumps(data), encoding="utf-8")  # JSON is valid YAML
    root = tmp_path / "hm"

    result = runner.invoke(cli.app, ["cards", "--config", str(config), "--root", str(root)])
    assert result.exit_code == 0, result.output
    paths = Paths(root)
    assert paths.cards.exists() and len(list(paths.items.glob("*.json"))) == 8
    assert paths.layouts.read_text(encoding="utf-8").startswith("layout,tool,description\nL01,,")

    # Rerunning keeps existing items (and the user's edits in them).
    item = json.loads(paths.item("hm-001").read_text(encoding="utf-8"))
    item["comment"] = "kézi"
    save_item(paths, item)
    runner.invoke(cli.app, ["cards", "--config", str(config), "--root", str(root)])
    assert json.loads(paths.item("hm-001").read_text(encoding="utf-8"))["comment"] == "kézi"

    (paths.exports / "bad name.txt").write_text("x", encoding="utf-8")
    (paths.exports / "own-001.txt").write_text("saját számla", encoding="utf-8")
    result = runner.invoke(cli.app, ["extract", "--root", str(root)])
    assert "own-001" in result.output and "bad name.txt" in result.output

    # One card typed and checked twice -> one row in the test set.
    text = paths.text("own-001").read_text(encoding="utf-8")
    assert text == "saját számla\n"
    card_item = json.loads(paths.item("hm-001").read_text(encoding="utf-8"))
    record = GeneratedRecord(
        "x", "domestic", "it", False, False, Invoice.model_validate(card_item["invoice"])
    )
    rendered = render(record, "classic_a").text
    paths.text("hm-001").write_text(rendered, encoding="utf-8")
    status = check_item(card_item, rendered).status
    assert status in ("ok", "warnings")
    add_check(card_item, rendered, date(2026, 12, 10))
    add_check(card_item, rendered, date(2026, 12, 11))
    save_item(paths, card_item)
    (root / "layouts.csv").write_text(
        "layout,tool,description\nL01,Word,klasszikus\n", encoding="utf-8"
    )

    result = runner.invoke(cli.app, ["build", "--root", str(root)])
    assert result.exit_code == 0, result.output
    rows = [json.loads(s) for s in paths.test_set.read_text(encoding="utf-8").splitlines()]
    assert [(r["id"], r["tool"]) for r in rows] == [("hm-001", "Word")]
    assert json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))["items"] == 1


def test_external2_set_name() -> None:
    # A second set must not share the first one's file stem: predictions_<stem>.jsonl in
    # results/<run>/ would be overwritten.
    assert Paths(Path("data/external2"), "test_external2").test_set.name == "test_external2.jsonl"
    assert Paths(Path("data/handmade")).test_set.name == "test_handmade.jsonl"


def test_external2_config_loads() -> None:
    cfg = load_config(ROOT / "configs/external2.yaml", HandmadeConfig)
    assert cfg.test_set_name == "test_external2"
    assert cfg.index_offset == 2_000_000 and cfg.templates_dir == Path("templates_external2")
    assert cfg.seed == 20261216 and cfg.scan_rate == 0.5
    # Every card lands on a layout with a template (L21...), each template exists once.
    cards = sum(cfg.quotas.values())
    used = {f"L{i // cfg.cards_per_layout + cfg.first_layout:02d}" for i in range(cards)}
    assert used == set(cfg.layouts) and len(cfg.layouts) == 11
    for spec in cfg.layouts.values():
        assert find_template(ROOT / cfg.templates_dir, spec.template)[1].exists()
    assert load_config(ROOT / "configs/handmade.yaml", HandmadeConfig).test_set_name == (
        "test_handmade"
    )


def test_cli_build_uses_config_set_name(tmp_path: Path, configs: Any) -> None:
    small, _ = configs
    config = tmp_path / "ext2.yaml"
    data = small.model_dump(mode="json") | {"test_set_name": "test_external2"}
    data["generation_config"] = str(ROOT / "configs/generation.yaml")
    config.write_text(json.dumps(data), encoding="utf-8")
    root = tmp_path / "ext2"
    root.mkdir()
    result = runner.invoke(cli.app, ["build", "--config", str(config), "--root", str(root)])
    assert result.exit_code == 0, result.output
    assert (root / "test_external2.jsonl").exists()
    assert not (root / "test_handmade.jsonl").exists()


def test_alt_text_rescues_values_split_by_layout(invoice_data: dict[str, Any]) -> None:
    split = GOOD_EMAIL.replace("Szoftverfejlesztés", "Szoftver-\nfejlesztés")
    invoice_data["line_items"][0]["description"] = "Szoftver-fejlesztés"
    item = _item(invoice_data)
    layout = split.replace("Szoftver-\nfejlesztés", "Szoftver-     30 000\nfejlesztés")
    assert check_item(item, layout).status == "problems"
    assert check_item(item, layout, alt_text=split).status in ("ok", "warnings")
    assert check_item(item, layout, alt_text="semmi").status == "problems"
