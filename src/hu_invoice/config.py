"""Typed configuration loaded from configs/*.yaml."""

from datetime import date
from pathlib import Path
from typing import Literal, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Scenario = Literal[
    "domestic",
    "aam_seller",
    "tam_service",
    "eu_goods",
    "eu_services",
    "eu_other",
    "export_goods",
    "third_country",
    "intl_other",
]

Rate = Field(ge=0, le=1)


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DateRange(_Config):
    start: date
    end: date

    @model_validator(mode="after")
    def _ordered(self) -> "DateRange":
        if self.end < self.start:
            raise ValueError("date_range.end is before date_range.start")
        return self


class MissingOptional(_Config):
    invoice_rate: float = Rate
    field_rate: float = Rate


class GenerationConfig(_Config):
    seed: int
    date_range: DateRange
    currency_weights: dict[Literal["HUF", "EUR", "USD"], float]
    foreign_currency_weights: dict[Literal["HUF", "EUR", "USD"], float]
    invoice_type_weights: dict[Literal["normal", "storno", "modifying", "advance"], float]
    payment_method_weights: dict[Literal["bank_transfer", "cash", "card", "other"], float]
    scenario_weights: dict[Scenario, float]
    line_count_weights: list[float] = Field(min_length=1)
    private_buyer_rate: float = Rate
    sole_trader_rate: float = Rate
    seller_eu_vat_rate: float = Rate
    three_block_account_rate: float = Rate
    iban_rate: float = Rate
    foreign_iban_rate: float = Rate
    buyer_eu_vat_rate: float = Rate
    buyer_bank_account_rate: float = Rate
    large_taxpayer_rate: float = Rate
    kbauk_rate: float = Rate
    eufade_rate: float = Rate
    fractional_quantity_rate: float = Rate
    fad_invoice_rate: float = Rate
    atk_line_rate: float = Rate
    missing_optional: MissingOptional


C = TypeVar("C", bound=BaseModel)


def load_config(path: Path, model: type[C]) -> C:
    """Load and validate a YAML config file."""
    with path.open(encoding="utf-8") as fh:
        return model.model_validate(yaml.safe_load(fh))
