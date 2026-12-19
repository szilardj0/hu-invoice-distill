"""A local review page for the hand-made test set: text on the left, label form on the right.

Standard library only; it listens on 127.0.0.1 and reads/writes the files described in
store.py. Saving re-runs the checker; "Ellenőriztem" records a review step (see
store.required_checks for how many an item needs).
"""

import json
from collections.abc import Callable
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from typing import Any

from pydantic import ValidationError

from hu_invoice.handmade.store import (
    ID_PATTERN,
    Paths,
    add_check,
    check_item,
    item_ids,
    item_state,
    load_item,
    read_check_text,
    read_order_text,
    read_text,
    save_item,
)
from hu_invoice.schema import Invoice


def summary(paths: Paths, item_id: str) -> dict[str, Any]:
    item = load_item(paths, item_id)
    state = item_state(paths, item)
    return {
        "id": item_id,
        "source": item["source"],
        "layout": item["layout"],
        "status": state.status,
        "checks": state.checks,
        "required": state.required,
        "done": state.done,
    }


def detail(paths: Paths, item_id: str) -> dict[str, Any]:
    item = load_item(paths, item_id)
    state = item_state(paths, item)
    return {
        "item": item,
        "text": read_text(paths, item_id),
        "check": check_item(
            item, read_check_text(paths, item_id), read_order_text(paths, item_id)
        ).to_json(),
        "checks": state.checks,
        "required": state.required,
        "done": state.done,
    }


def update(paths: Paths, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Store the edited label; a valid one is stored in canonical form (numbers as numbers)."""
    item = load_item(paths, item_id)
    invoice = body.get("invoice")
    try:
        item["invoice"] = Invoice.model_validate(invoice).model_dump(mode="json")
    except ValidationError:
        item["invoice"] = invoice  # keep the user's work; the checker lists what is wrong
    item["layout"] = body.get("layout") or item["layout"]
    item["comment"] = body.get("comment", item["comment"])
    item["excluded"] = bool(body.get("excluded", item.get("excluded", False)))
    save_item(paths, item)
    return detail(paths, item_id)


def mark_checked(paths: Paths, item_id: str, today: date) -> dict[str, Any] | None:
    item = load_item(paths, item_id)
    check = check_item(item, read_check_text(paths, item_id), read_order_text(paths, item_id))
    if check.status not in ("ok", "warnings"):
        return None
    add_check(item, read_text(paths, item_id), today)
    save_item(paths, item)
    return detail(paths, item_id)


def make_handler(
    paths: Paths, today: Callable[[], date] = date.today
) -> type[BaseHTTPRequestHandler]:
    page = files("hu_invoice.handmade").joinpath("review.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return  # keep the console quiet

        body_read = False

        def _read_body(self) -> bytes:
            self.body_read = True
            return self.rfile.read(int(self.headers.get("Content-Length", 0)))

        def _send(self, status: int, body: bytes, kind: str = "application/json") -> None:
            if not self.body_read:
                self._read_body()  # drain it: replying without reading resets the socket on Windows
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data: Any) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))

        def _item_id(self, suffix: str = "") -> str | None:
            parts = self.path.strip("/").split("/")
            expected = 3 + (1 if suffix else 0)
            if len(parts) != expected or parts[:2] != ["api", "items"]:
                return None
            if suffix and parts[3] != suffix:
                return None
            item_id = parts[2]
            if not ID_PATTERN.match(item_id) or not paths.item(item_id).exists():
                return None
            return item_id

        def do_GET(self) -> None:
            if self.path == "/":
                self._send(200, page, "text/html")
            elif self.path == "/api/items":
                self._json(200, [summary(paths, i) for i in item_ids(paths)])
            elif (item_id := self._item_id()) is not None:
                self._json(200, detail(paths, item_id))
            else:
                self._json(404, {"error": "not found"})

        def do_PUT(self) -> None:
            item_id = self._item_id()
            if item_id is None:
                self._json(404, {"error": "not found"})
                return
            try:
                body = json.loads(self._read_body() or b"{}")
            except json.JSONDecodeError:
                self._json(400, {"error": "invalid JSON"})
                return
            self._json(200, update(paths, item_id, body))

        def do_POST(self) -> None:
            item_id = self._item_id("check")
            if item_id is None:
                self._json(404, {"error": "not found"})
                return
            result = mark_checked(paths, item_id, today())
            if result is None:
                self._json(409, {"error": "Előbb javítsd a hibákat."})
            else:
                self._json(200, result)

    return Handler


def serve(paths: Paths, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(paths))
