"""The extraction schema meets strict JSON-schema decoding rules and matches schema.Invoice."""

from typing import Any

from hu_invoice.prompts import extraction_schema, response_format
from hu_invoice.schema import Invoice


def _objects(node: Any) -> list[dict[str, Any]]:
    """Every JSON-schema object node (type: object) in the tree."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for v in node.values():
            found += _objects(v)
    elif isinstance(node, list):
        for v in node:
            found += _objects(v)
    return found


def _keys(node: Any) -> set[str]:
    if isinstance(node, dict):
        return set(node) | {k for v in node.values() for k in _keys(v)}
    if isinstance(node, list):
        return {k for v in node for k in _keys(v)}
    return set()


def test_every_object_is_closed_and_fully_required() -> None:
    objects = _objects(extraction_schema())
    assert len(objects) == 3  # Invoice, Party, LineItem
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])


def test_no_titles_or_formats_and_dates_are_described() -> None:
    schema = extraction_schema()
    assert not {"title", "format"} & _keys(schema)
    assert schema["properties"]["issue_date"]["description"] == "ISO date, YYYY-MM-DD"
    nullable = schema["properties"]["due_date"]["anyOf"]
    assert {"type": "null"} in nullable


def test_date_format_keeps_dates_constrained() -> None:
    schema = extraction_schema(date_format=True)
    assert schema["properties"]["issue_date"]["format"] == "date"
    assert {"type": "string", "format": "date", "description": "ISO date, YYYY-MM-DD"} in schema[
        "properties"
    ]["due_date"]["anyOf"]
    assert "title" not in _keys(schema)
    assert response_format(date_format=True)["json_schema"]["schema"] == schema
    assert extraction_schema() != schema  # the default, sent to the teacher, stays format-free


def test_schema_fields_match_the_pydantic_model() -> None:
    schema = extraction_schema()
    assert list(schema["properties"]) == list(Invoice.model_fields)
    vat = schema["$defs"]["LineItem"]["properties"]["vat_rate"]["enum"]
    assert "FAD" in vat and "27" in vat
    assert schema["properties"]["total_net"] == {"type": "number"}


def test_response_format_is_strict_json_schema() -> None:
    rf = response_format()
    assert rf["type"] == "json_schema"
    assert rf["json_schema"]["strict"] is True
    assert rf["json_schema"]["schema"] == extraction_schema()
