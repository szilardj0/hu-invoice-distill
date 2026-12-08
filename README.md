# hu-invoice-distill

Distilling a large teacher LLM into a small (1–3B) open-weight student model that extracts structured JSON from Hungarian invoices, with honest benchmarks of accuracy, cost and latency.

**Status:** early development (Phase 0: repo setup). Results tables will be generated here by `make report`.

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
