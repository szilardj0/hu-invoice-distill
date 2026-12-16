"""Typed configuration loaded from configs/*.yaml."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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


class Price(_Config):
    """USD per million tokens."""

    input: Decimal = Field(default=Decimal(0), ge=0)
    output: Decimal = Field(default=Decimal(0), ge=0)


class TeacherConfig(_Config):
    """One OpenAI-compatible chat endpoint (SPEC §6)."""

    name: str
    base_url: str
    model: str
    # Name of the environment variable holding the API key; None for a local server.
    api_key_env: str | None = None
    seed: int
    # Sent with every request and part of the cache key (temperature, max_tokens, ...).
    params: dict[str, Any] = Field(default_factory=dict)
    # What the endpoint bills: 0 for a local server or a free tier.
    billed_price: Price = Price()
    requests_per_minute: float | None = Field(default=None, gt=0)
    # Constrain extraction outputs to the invoice JSON schema (prompts.response_format).
    structured_output: bool = False
    # Keep `format: date` on date fields (prompts.extraction_schema). llama-server and vLLM
    # enforce it; Groq's strict mode does not accept it, so the teacher ran without it.
    date_format: bool = False
    # Records rendered at once; a local llama-server serves as many as it has slots (-np).
    concurrency: int = Field(default=1, ge=1)
    timeout_s: float = Field(default=300, gt=0)
    max_retries: int = Field(default=5, ge=0)
    # A 429 asking to wait longer than this means a daily limit: stop, rerun later.
    max_retry_wait_s: float = Field(default=120, ge=0)
    cache_dir: Path = Path(".cache/teacher")
    # Part of the cache key, never sent: names what the model name alone does not, e.g. the
    # exact GGUF and server flags of a fine-tuned student (train.serve_config).
    cache_salt: str | None = None
    cost_log: Path = Path("results/costs.jsonl")

    @model_validator(mode="after")
    def _date_format_needs_a_schema(self) -> "TeacherConfig":
        if self.date_format and not self.structured_output:
            raise ValueError("date_format only applies with structured_output: true")
        return self


class NoiseConfig(_Config):
    """OCR-style corruption (SPEC §5.2); rates are per eligible unit, see noise.py."""

    seed: int
    sample_rate: float = Rate
    char_swap_rate: float = Rate
    accent_drop_rate: float = Rate
    line_break_rate: float = Rate
    merge_columns_rate: float = Rate
    stray_text_rate: float = Rate


class LeakageConfig(_Config):
    """Near-duplicate check between every test item and train + val (SPEC §5.3)."""

    shingle_size: int = Field(default=5, ge=1)
    threshold: float = Field(default=0.8, gt=0, le=1)  # fail at or above this Jaccard
    # Pairs at or above this are listed in the report, to show how far below the bar we are.
    report_threshold: float = Field(default=0.5, gt=0, le=1)
    # Test sets beyond the synthetic one, checked when the file exists.
    extra_test_sets: list[Path] = Field(default_factory=list)


class DataConfig(_Config):
    """Records + renders -> train/val/test JSONL (SPEC §5.3)."""

    seed: int
    records: Path
    teacher_renders: Path  # renders.jsonl from teacher-render; used for the records it covers
    noise_config: Path
    val_size: int = Field(ge=1)
    test_size: int = Field(ge=1)
    # Template ids whose layouts only the synthetic test set sees.
    test_only_templates: list[str] = Field(min_length=1)
    # Share of template-rendered test samples drawn from test_only_templates (rest: seen ones).
    test_unseen_share: float = Rate
    out_dir: Path = Path("data")
    leakage: LeakageConfig = LeakageConfig()
    # v2 options (all off by default, so v1 output is unchanged):
    extra_templates: list[str] = Field(default_factory=list)  # ids from render.EXTRA_TEMPLATES
    ocr_config: Path | None = None  # an OcrNoiseConfig YAML: a share of samples is real OCR
    write_splits: list[Literal["train", "val", "test"]] = Field(
        default=["train", "val", "test"], min_length=1
    )
    # The synthetic test set the leakage check reads; None: out_dir/test/test.jsonl.
    test_path: Path | None = None


class FontConfig(_Config):
    """A font the OCR-noise pass rasterizes text with."""

    name: str
    path: Path
    size_pt: int = Field(ge=1)

    @field_validator("path")
    @classmethod
    def _exists(cls, path: Path) -> Path:
        if not path.is_file():
            raise ValueError(f"font file not found: {path}")
        return path


class OcrNoiseConfig(_Config):
    """Training text rendered, scanned and read back by Tesseract (generator/ocr_noise.py)."""

    seed: int
    sample_rate: float = Rate
    fonts: list[FontConfig] = Field(min_length=1)
    # An OCR result shorter than this share of the clean text's characters counts as a failure.
    min_char_ratio: float = Field(default=0.5, ge=0, le=1)
    workers: int = Field(default=4, ge=1)
    cache_dir: Path = Path(".cache/ocr_noise")
    tesseract_path: Path
    tessdata_dir: Path | None = None


HandmadeCategory = Literal[
    "storno",
    "modifying",
    "advance",
    "foreign_currency",
    "foreign_buyer",
    "vat_exempt",
    "long",
    "missing_optional",
    "private_buyer",
    "domestic_normal",
]


class LayoutConfig(_Config):
    template: str
    number_style: Literal["space_comma", "dot_comma", "plain_comma", "plain_dot"]
    date_style: Literal["dotted", "spaced", "long", "iso"]


class HandmadeConfig(_Config):
    """The hand-made test set (SPEC §5.3): which held-out records become data cards."""

    seed: int
    generation_config: Path
    # Card records use indices from here on; gen-records uses 0..N-1, so they never overlap.
    index_offset: int = Field(ge=1_000_000)
    max_line_items: int = Field(ge=1)
    cards_per_layout: int = Field(ge=1)
    # Number of the first layout id (L01 by default); a second set numbers on (L21...).
    first_layout: int = Field(default=1, ge=1)
    # Cards per category, filled rarest first; the total is the number of cards.
    quotas: dict[HandmadeCategory, int]
    # Automatic filling (handmade/fill.py): layout id -> third-party template and its styles.
    templates_dir: Path = Path("templates_external")
    layouts: dict[str, LayoutConfig] = Field(default_factory=dict)
    scan_rate: float = Field(default=0.3, ge=0, le=1)  # share of filled cards scanned + OCR'd
    spot_check_size: int = Field(default=40, ge=0)  # random auto-accepted items reviewed by hand
    edge_path: Path = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    tesseract_path: Path = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")
    # Language data outside the install (None: Tesseract's own tessdata folder).
    tessdata_dir: Path | None = None
    # File stem of the finished set; it names results/<run>/predictions_<stem>.jsonl, so two
    # external sets must not share it.
    test_set_name: str = "test_handmade"


class LoraConfig(_Config):
    r: int = Field(default=16, ge=1)
    alpha: int = Field(default=32, ge=1)
    dropout: float = Field(default=0.05, ge=0, lt=1)
    # All linear projections of the language model (SPEC §7).
    target_modules: list[str] = Field(
        default_factory=lambda: [
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ]
    )


class TrainConfig(_Config):
    """LoRA / QLoRA fine-tuning of a student on (invoice text, gold JSON) pairs (SPEC §7)."""

    seed: int  # training randomness (LoRA init, data order, dropout)
    # Seed of the train subset (select_rows); None: `seed`. Fix it when only the training
    # randomness should vary between runs, e.g. the 3 seeds of one ablation point.
    data_seed: int | None = None
    base_model: str  # Hugging Face id of the instruction model
    # Serving config of the untuned model (configs/students/); the trained one is served alike.
    student_config: Path
    # Unsloth loader: FastLanguageModel ("language") or FastModel ("model", e.g. Gemma 4).
    loader: Literal["language", "model"] = "language"
    load_in_4bit: bool  # True: QLoRA; False: LoRA on the 16-bit base
    # Passed to the chat template, the same as at inference (e.g. enable_thinking: false).
    chat_template_kwargs: dict[str, Any] = Field(default_factory=dict)
    max_seq_length: int = Field(default=4096, ge=256)
    train_data: Path = Path("data/train/train.jsonl")
    # First N rows of a seeded shuffle (None: all): nested subsets for the size ablation.
    train_size: int | None = Field(default=None, ge=1)
    # Ablation 4: False trains on the clean text of the same records (no OCR noise).
    include_noisy: bool = True
    lora: LoraConfig = LoraConfig()
    learning_rate: float = Field(default=2e-4, gt=0)
    lr_scheduler: str = "cosine"
    warmup_ratio: float = Field(default=0.03, ge=0, lt=1)
    epochs: float = Field(default=2, gt=0)
    # 1 x 16: exactly 16 documents per optimizer step (SPEC §7) with no padding and no packing.
    per_device_batch_size: int = Field(default=1, ge=1)
    gradient_accumulation_steps: int = Field(default=16, ge=1)
    # Pack documents into full rows. False is checked after the trainer is built (no library
    # default may change the batch shape). None leaves Unsloth's default, under which it packs
    # and changes gradient accumulation per model: how the pilots ran (docs/decisions.md).
    packing: bool | None = False
    # Save a checkpoint every N optimizer steps (None: never), so `train --resume` can continue
    # an interrupted run, e.g. on a preemptible cloud GPU.
    checkpoint_steps: int | None = Field(default=None, ge=1)
    leakage_manifest: Path = Path("data/MANIFEST_leakage.json")
    # Merged weights and GGUF files: large, so outside the repository.
    artifacts_dir: Path = Path("~/llm/models/finetuned")
    # llama.cpp source at the commit of the local llama-server build (convert_hf_to_gguf.py).
    llama_cpp_src: Path = Path("~/llm/llama.cpp-src")
    gguf_type: Literal["q8_0", "bf16", "f16"] = "q8_0"  # same quantization as the baselines
    # Extra llama-server flags for the trained model (export.json; scripts/with_llama_server.sh),
    # e.g. ["--reasoning-format", "none"] where the chat handler misreads plain JSON as reasoning.
    server_args: list[str] = Field(default_factory=list)


C = TypeVar("C", bound=BaseModel)


def load_config(path: Path, model: type[C]) -> C:
    """Load and validate a YAML config file."""
    with path.open(encoding="utf-8") as fh:
        return model.model_validate(yaml.safe_load(fh))
