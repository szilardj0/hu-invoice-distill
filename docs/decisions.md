# Design decisions

Short log of non-obvious choices and why. Newest at the bottom.

## 2026-12-08 — Phase 0: repo setup

- **Python 3.12 pinned in `.python-version`** (`requires-python >=3.11`). 3.12 is the newest version the GPU stack (PyTorch, vLLM, Unsloth) supports reliably; CI also tests 3.11 so the declared floor stays honest.
- **Heavy ML dependencies are optional extras, added in the phase that needs them.** Phase 0 installs only the core (Pydantic, Typer, PyYAML) plus dev tools, so `make setup` is fast, works on Windows/CPU, and CI stays cheap. vLLM does not install on Windows, so it will live in a separate `serve-gpu` extra.
- **Makefile targets for later phases exist now and fail loudly** ("not implemented yet (Phase N)"), so the command list in CLAUDE.md is complete from day one and nothing silently does nothing.
- **`docs/SPEC.md`** is the spec's home (it started in the repo root; CLAUDE.md refers to `docs/SPEC.md`).
