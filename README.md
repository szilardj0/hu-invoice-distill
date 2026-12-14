# hu-invoice-distill

Distilling a large teacher LLM into a small (1–3B) open-weight student model that extracts structured JSON from Hungarian invoices, with honest benchmarks of accuracy, cost and latency.

**Status:** Phase 6 (fine-tuning). The teacher baseline and the student pilots are done; results tables will be generated here by `make report` once the final runs are in. Progress and every number so far: [docs/decisions.md](docs/decisions.md).

- Design: [docs/SPEC.md](docs/SPEC.md)
- Decision log: [docs/decisions.md](docs/decisions.md)

## Development

Requires [uv](https://docs.astral.sh/uv/) and GNU make.

```bash
make setup   # install dependencies and git hooks
make lint    # ruff + mypy --strict
make test    # pytest
```

All companies, people, tax numbers and bank accounts in this project are synthetic.
