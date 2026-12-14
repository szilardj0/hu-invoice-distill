"""Teacher client: an OpenAI-compatible chat endpoint with a disk cache and a cost log (SPEC §6).

Every call is cached on disk, keyed by a hash of model + messages + params, so reruns are free
and a job stopped by a rate limit resumes where it left off. Each uncached call appends one line
(tokens and billed cost) to the cost log.
"""

import hashlib
import json
import os
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from hu_invoice.config import Price, TeacherConfig

Message = dict[str, str]

_RETRY_STATUSES = frozenset({408, 409, 429, 500, 502, 503, 504})
_MILLION = Decimal(1_000_000)


class TeacherError(RuntimeError):
    """The endpoint failed and retrying did not help."""


class RateLimitedError(TeacherError):
    """The endpoint asks to wait longer than max_retry_wait_s (typically a daily quota)."""


class SchemaRejectedError(TeacherError):
    """The endpoint refused the model's output for not matching the requested JSON schema.

    Groq does this even in strict mode, and returns the rejected text as `failed_generation`.
    That text is the model's real answer, so it is kept as the output, not retried away.
    """

    def __init__(self, problem: str, generation: str) -> None:
        super().__init__(problem)
        self.generation = generation


def _schema_rejection(response: httpx.Response) -> str | None:
    """The rejected generation, when a 400 says the output failed the JSON schema."""
    try:
        error = response.json()["error"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(error, dict) or error.get("code") != "json_validate_failed":
        return None
    generation = error.get("failed_generation")
    return generation if isinstance(generation, str) else ""


@dataclass(frozen=True)
class Completion:
    text: str
    finish_reason: str | None
    prompt_tokens: int
    completion_tokens: int
    cached: bool
    cache_key: str


def cache_key(
    model: str, messages: Sequence[Message], params: dict[str, Any], salt: str | None = None
) -> str:
    payload: dict[str, Any] = {"model": model, "messages": list(messages), "params": params}
    if salt is not None:  # absent rather than null, so unsalted keys stay as they were
        payload["salt"] = salt
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def call_cost(price: Price, prompt_tokens: int, completion_tokens: int) -> Decimal:
    return (price.input * prompt_tokens + price.output * completion_tokens) / _MILLION


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


class Teacher:
    """Thread-safe client: calls may run concurrently. Inject client, sleep, clock in tests."""

    def __init__(
        self,
        cfg: TeacherConfig,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cfg = cfg
        headers = {"Content-Type": "application/json"}
        if cfg.api_key_env is not None:
            key = os.environ.get(cfg.api_key_env)
            if not key:
                raise TeacherError(f"Set the {cfg.api_key_env} environment variable.")
            headers["Authorization"] = f"Bearer {key}"
        self._client = client or httpx.Client(timeout=cfg.timeout_s)
        self._headers = headers
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._next_slot: float | None = None  # earliest start of the next request

    # ------------------------------------------------------------ cache

    def key(self, messages: Sequence[Message], extra: Mapping[str, Any] | None = None) -> str:
        """Cache key of a call; `extra` request fields (e.g. response_format) are part of it."""
        return cache_key(
            self.cfg.model, messages, {**self.cfg.params, **(extra or {})}, self.cfg.cache_salt
        )

    def _cache_path(self, key: str) -> Path:
        return self.cfg.cache_dir / key[:2] / f"{key}.json"

    def is_cached(
        self, messages: Sequence[Message], extra: Mapping[str, Any] | None = None
    ) -> bool:
        return self._cache_path(self.key(messages, extra)).exists()

    # ------------------------------------------------------------ calls

    def complete(
        self, messages: Sequence[Message], extra: Mapping[str, Any] | None = None
    ) -> Completion:
        """One chat completion, from the cache when the same call was made before.

        `extra` adds request fields beyond the config's params (e.g. response_format).
        """
        key = self.key(messages, extra)
        path = self._cache_path(key)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return Completion(
                text=data["text"],
                finish_reason=data["finish_reason"],
                prompt_tokens=data["prompt_tokens"],
                completion_tokens=data["completion_tokens"],
                cached=True,
                cache_key=key,
            )

        payload = {"model": self.cfg.model, "messages": list(messages), **self.cfg.params}
        try:
            body = self._post({**payload, **(extra or {})})
        except SchemaRejectedError as exc:
            # No usage is reported for a rejected output: tokens are logged as 0.
            body = {
                "choices": [
                    {"message": {"content": exc.generation}, "finish_reason": "schema_rejected"}
                ],
                "usage": {},
            }
        try:
            choice = body["choices"][0]
            text = choice["message"].get("content") or ""
            # Reasoning models return their reasoning apart (Groq: "reasoning", llama.cpp:
            # "reasoning_content"); kept for error analysis.
            reasoning = choice["message"].get("reasoning") or choice["message"].get(
                "reasoning_content"
            )
            finish_reason = choice.get("finish_reason")
            usage = body.get("usage") or {}
            prompt_tokens = int(usage.get("prompt_tokens", 0))
            completion_tokens = int(usage.get("completion_tokens", 0))
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise TeacherError(f"Unexpected response shape: {str(body)[:300]}") from exc

        record = {
            "text": text,
            "finish_reason": finish_reason,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "reasoning": reasoning,
            "model": self.cfg.model,
            "params": self.cfg.params,
            "extra": dict(extra or {}),
            "messages": list(messages),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)  # atomic: an interrupted write never leaves a half cache entry
        self._log_cost(key, prompt_tokens, completion_tokens)
        return Completion(text, finish_reason, prompt_tokens, completion_tokens, False, key)

    def _throttle(self) -> None:
        """Space request starts 60/rpm s apart, also across threads (each reserves a slot)."""
        rpm = self.cfg.requests_per_minute
        if rpm is None:
            return
        with self._lock:
            now = self._clock()
            start = now if self._next_slot is None else max(now, self._next_slot)
            self._next_slot = start + 60.0 / rpm
        if start > now:
            self._sleep(start - now)

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        problem = ""
        for attempt in range(self.cfg.max_retries + 1):
            self._throttle()
            wait: float | None = None
            try:
                response = self._client.post(url, json=payload, headers=self._headers)
            except httpx.TransportError as exc:
                problem = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code == 200:
                    result: dict[str, Any] = response.json()
                    return result
                problem = f"HTTP {response.status_code}: {response.text[:300]}"
                if response.status_code == 400:
                    generation = _schema_rejection(response)
                    if generation is not None:
                        raise SchemaRejectedError(problem, generation)
                if response.status_code not in _RETRY_STATUSES:
                    raise TeacherError(problem)
                wait = _retry_after(response)
                if wait is not None and wait > self.cfg.max_retry_wait_s:
                    raise RateLimitedError(f"{problem} (retry after {wait:.0f} s)")
            if attempt < self.cfg.max_retries:
                self._sleep(wait if wait is not None else min(2.0**attempt, 60.0))
        raise TeacherError(f"Gave up after {self.cfg.max_retries + 1} attempts: {problem}")

    def _log_cost(self, key: str, prompt_tokens: int, completion_tokens: int) -> None:
        cost = call_cost(self.cfg.billed_price, prompt_tokens, completion_tokens)
        entry = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "teacher": self.cfg.name,
            "model": self.cfg.model,
            "cache_key": key,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "billed_usd": float(cost),
        }
        self.cfg.cost_log.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self.cfg.cost_log.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
