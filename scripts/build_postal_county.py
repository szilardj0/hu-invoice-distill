"""Build src/hu_invoice/resources/postal_county.json (postal code -> NAV county code).

Inputs (git-ignored, see docs/superpowers/specs/2026-12-23-taxfix-design.md):
- data/reference/posta/Iranyitoszam-Internet_uj.xlsx: Magyar Posta postcode table
  (posta.hu, last modified 2026-11-18), sheet 1 "Települések": IRSZ, Település, Településrész.
- data/reference/wikidata/settlements_counties.json: result of
  scripts/wikidata_settlement_counties.rq on query.wikidata.org (CC0), retrieved 2026-12-23.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Annotated, Any

import openpyxl
import typer

from hu_invoice.postal_county import join_postal_counties

# Settlements with no Wikidata county, accepted as gaps: the rule takes no action on their postal
# codes. Bedő (Hajdú-Bihar): the Hungarian label "Bedő" resolves only to a disambiguation page and
# two name items on 2026-12-23, so the query (which needs a KSH code, P939) cannot find it.
KNOWN_MISSING = {"Bedő"}

app = typer.Typer(add_completion=False)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def posta_rows(path: Path) -> list[tuple[str, str]]:
    """(postal code, settlement) pairs: the settlement sheet, plus the street sheets of the
    cities with several postal codes ("Bp.u.", "Miskolc u.", ...), whose codes are listed
    only there."""
    book = openpyxl.load_workbook(path, read_only=True)
    rows: list[tuple[str, str]] = []
    for row in list(book.worksheets[0].iter_rows(values_only=True))[2:]:
        code, settlement = row[0], row[1]
        if code is not None and settlement is not None:
            rows.append((f"{int(code):04d}", str(settlement)))
    for sheet in book.worksheets[1:]:
        if not sheet.title.endswith("u."):
            continue
        city = "Budapest" if sheet.title.startswith("Bp") else sheet.title.removesuffix(" u.")
        for row in list(sheet.iter_rows(values_only=True))[1:]:
            if isinstance(row[0], int | float) or str(row[0] or "").strip().isdigit():
                rows.append((f"{int(str(row[0]).strip().split('.')[0]):04d}", city))
    return rows


def wikidata_counties(path: Path) -> dict[str, str]:
    bindings = json.loads(path.read_text(encoding="utf-8"))["results"]["bindings"]
    out: dict[str, str] = {}
    for b in bindings:
        if "countyName" in b:
            out[b["name"]["value"]] = b["countyName"]["value"].removesuffix(" megye")
    return out


@app.command()
def main(
    posta: Annotated[Path, typer.Option()] = Path(
        "data/reference/posta/Iranyitoszam-Internet_uj.xlsx"
    ),
    wikidata_json: Annotated[Path, typer.Option()] = Path(
        "data/reference/wikidata/settlements_counties.json"
    ),
    query: Annotated[Path, typer.Option()] = Path("scripts/wikidata_settlement_counties.rq"),
    out: Annotated[Path, typer.Option()] = Path("src/hu_invoice/resources/postal_county.json"),
    config: Annotated[Path | None, typer.Option(help="Unused: inputs are the files above.")] = None,
    seed: Annotated[int | None, typer.Option(help="Unused: the join is deterministic.")] = None,
) -> None:
    """Join the Posta table with the Wikidata counties and write the package table."""
    del config, seed
    table, missing = join_postal_counties(posta_rows(posta), wikidata_counties(wikidata_json))
    unexpected = set(missing) - KNOWN_MISSING
    if unexpected:
        typer.echo(f"settlements without a county: {sorted(unexpected)}", err=True)
        raise typer.Exit(code=1)
    doc: dict[str, Any] = {
        "sources": {
            "posta": {"file": posta.name, "sha256": _sha256(posta), "last_modified": "2026-11-18"},
            "wikidata": {
                "query": query.as_posix(),
                "query_sha256": _sha256(query),
                "result_sha256": _sha256(wikidata_json),
                "retrieved": "2026-12-23",
                "license": "CC0",
            },
            "known_missing": sorted(KNOWN_MISSING),
        },
        "postal_county": table,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(table)} postal codes -> {out}; missing: {missing}", file=sys.stderr)


if __name__ == "__main__":
    app()
