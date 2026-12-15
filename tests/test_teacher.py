import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from hu_invoice.config import Price, TeacherConfig, load_config
from hu_invoice.teacher import (
    RateLimitedError,
    Teacher,
    TeacherError,
    cache_key,
    call_cost,
)

MESSAGES = [{"role": "user", "content": "Írj egy számlát."}]


def _ok(text: str = "Számla szövege", prompt: int = 100, completion: int = 50) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
        },
    )


def _cfg(tmp_path: Path, **overrides: Any) -> TeacherConfig:
    data: dict[str, Any] = {
        "name": "t",
        "base_url": "http://teacher.test/v1/",
        "model": "m",
        "seed": 1,
        "params": {"temperature": 0.5},
        "billed_price": {"input": "2", "output": "10"},
        "max_retries": 2,
        "cache_dir": tmp_path / "cache",
        "cost_log": tmp_path / "costs.jsonl",
    }
    data.update(overrides)
    return TeacherConfig.model_validate(data)


class Recorder:
    """A MockTransport handler that replays responses and records requests."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _teacher(cfg: TeacherConfig, handler: Recorder, sleeps: list[float] | None = None) -> Teacher:
    record = sleeps if sleeps is not None else []
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Teacher(cfg, client=client, sleep=record.append, clock=lambda: 0.0)


def test_cache_salt_changes_the_key_and_no_salt_keeps_old_keys() -> None:
    params = {"temperature": 0.5}
    plain = cache_key("m", MESSAGES, params)
    assert plain == cache_key("m", MESSAGES, params, None)
    assert plain != cache_key("m", MESSAGES, params, "gguf=abc")
    assert cache_key("m", MESSAGES, params, "gguf=abc") != cache_key("m", MESSAGES, params, "x")
    # The hash of the unsalted payload, as written before salts existed.
    blob = json.dumps(
        {"messages": list(MESSAGES), "model": "m", "params": params},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    assert plain == hashlib.sha256(blob.encode("utf-8")).hexdigest()


def test_cache_key_is_stable_and_sensitive() -> None:
    base = cache_key("m", MESSAGES, {"temperature": 0.5, "max_tokens": 10})
    assert base == cache_key("m", MESSAGES, {"max_tokens": 10, "temperature": 0.5})
    assert base != cache_key("m2", MESSAGES, {"temperature": 0.5, "max_tokens": 10})
    assert base != cache_key("m", MESSAGES, {"temperature": 0.6, "max_tokens": 10})
    other = [{"role": "user", "content": "Írj két számlát."}]
    assert base != cache_key("m", other, {"temperature": 0.5, "max_tokens": 10})


def test_call_cost_by_hand() -> None:
    # 1000 in x $2/M + 500 out x $10/M = 0.002 + 0.005
    assert call_cost(Price(input=Decimal(2), output=Decimal(10)), 1000, 500) == Decimal("0.007")


def test_complete_posts_and_parses(tmp_path: Path) -> None:
    handler = Recorder(_ok())
    result = _teacher(_cfg(tmp_path), handler).complete(MESSAGES)
    assert result.text == "Számla szövege"
    assert (result.finish_reason, result.prompt_tokens, result.completion_tokens) == (
        "stop",
        100,
        50,
    )
    assert not result.cached
    request = handler.requests[0]
    assert str(request.url) == "http://teacher.test/v1/chat/completions"
    assert json.loads(request.content) == {"model": "m", "messages": MESSAGES, "temperature": 0.5}
    assert "authorization" not in request.headers


def test_second_call_comes_from_cache_and_costs_nothing(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    handler = Recorder(_ok())
    teacher = _teacher(cfg, handler)
    assert not teacher.is_cached(MESSAGES)
    first = teacher.complete(MESSAGES)
    assert teacher.is_cached(MESSAGES)
    second = _teacher(cfg, Recorder()).complete(MESSAGES)  # a fresh client: nothing to replay
    assert second.cached
    assert (second.text, second.cache_key) == (first.text, first.cache_key)
    lines = cfg.cost_log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["billed_usd"] == pytest.approx(0.0007)  # 100 x 2/M + 50 x 10/M
    assert (entry["prompt_tokens"], entry["completion_tokens"], entry["teacher"]) == (100, 50, "t")


def test_cache_keeps_hungarian_text_readable(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    result = _teacher(cfg, Recorder(_ok("Árvíztűrő tükörfúrógép"))).complete(MESSAGES)
    files = list(cfg.cache_dir.rglob("*.json"))
    assert [f.stem for f in files] == [result.cache_key]
    assert "Árvíztűrő tükörfúrógép" in files[0].read_text(encoding="utf-8")


def test_api_key_comes_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path, api_key_env="TEST_TEACHER_KEY")
    monkeypatch.delenv("TEST_TEACHER_KEY", raising=False)
    with pytest.raises(TeacherError, match="TEST_TEACHER_KEY"):
        Teacher(cfg)
    monkeypatch.setenv("TEST_TEACHER_KEY", "abc")
    handler = Recorder(_ok())
    _teacher(cfg, handler).complete(MESSAGES)
    assert handler.requests[0].headers["authorization"] == "Bearer abc"


def test_retries_server_errors_with_backoff(tmp_path: Path) -> None:
    sleeps: list[float] = []
    handler = Recorder(httpx.Response(503), httpx.ConnectError("down"), _ok())
    result = _teacher(_cfg(tmp_path), handler, sleeps).complete(MESSAGES)
    assert result.text == "Számla szövege"
    assert sleeps == [1.0, 2.0]


def test_honours_a_short_retry_after(tmp_path: Path) -> None:
    sleeps: list[float] = []
    handler = Recorder(httpx.Response(429, headers={"Retry-After": "7"}), _ok())
    _teacher(_cfg(tmp_path), handler, sleeps).complete(MESSAGES)
    assert sleeps == [7.0]


def test_a_long_retry_after_stops_the_job(tmp_path: Path) -> None:
    handler = Recorder(httpx.Response(429, headers={"Retry-After": "3600"}))
    with pytest.raises(RateLimitedError, match="3600"):
        _teacher(_cfg(tmp_path), handler).complete(MESSAGES)


def test_gives_up_after_max_retries(tmp_path: Path) -> None:
    handler = Recorder(httpx.Response(500), httpx.Response(500), httpx.Response(500))
    with pytest.raises(TeacherError, match="3 attempts"):
        _teacher(_cfg(tmp_path), handler).complete(MESSAGES)
    assert len(handler.requests) == 3


def test_client_errors_are_not_retried(tmp_path: Path) -> None:
    handler = Recorder(httpx.Response(400, text="bad request"))
    with pytest.raises(TeacherError, match="HTTP 400"):
        _teacher(_cfg(tmp_path), handler).complete(MESSAGES)
    assert len(handler.requests) == 1


def test_unparsable_retry_after_falls_back_to_backoff(tmp_path: Path) -> None:
    sleeps: list[float] = []
    handler = Recorder(httpx.Response(429, headers={"Retry-After": "soon"}), _ok())
    _teacher(_cfg(tmp_path), handler, sleeps).complete(MESSAGES)
    assert sleeps == [1.0]


def test_unexpected_response_shape(tmp_path: Path) -> None:
    handler = Recorder(httpx.Response(200, json={"error": "nope"}))
    with pytest.raises(TeacherError, match="Unexpected response"):
        _teacher(_cfg(tmp_path), handler).complete(MESSAGES)


def test_missing_content_and_usage_are_tolerated(tmp_path: Path) -> None:
    handler = Recorder(httpx.Response(200, json={"choices": [{"message": {"content": None}}]}))
    result = _teacher(_cfg(tmp_path), handler).complete(MESSAGES)
    assert (result.text, result.finish_reason, result.prompt_tokens) == ("", None, 0)


def test_throttles_to_requests_per_minute(tmp_path: Path) -> None:
    sleeps: list[float] = []
    now = [100.0]
    handler = Recorder(_ok("a"), _ok("b"))
    client = httpx.Client(transport=httpx.MockTransport(handler))
    teacher = Teacher(
        _cfg(tmp_path, requests_per_minute=20),
        client=client,
        sleep=sleeps.append,
        clock=lambda: now[0],
    )
    teacher.complete(MESSAGES)
    now[0] = 101.0
    teacher.complete([{"role": "user", "content": "más"}])
    assert sleeps == [pytest.approx(2.0)]  # 3 s between requests, 1 s already passed


@pytest.mark.parametrize("name", ["render_local", "render_local_gptoss", "extract_free"])
def test_shipped_teacher_configs_load(name: str) -> None:
    cfg = load_config(Path(f"configs/teacher/{name}.yaml"), TeacherConfig)
    assert cfg.billed_price == Price()  # the free path costs nothing (docs/decisions.md)


def test_paid_teacher_config_shares_the_free_cache() -> None:
    free = load_config(Path("configs/teacher/extract_free.yaml"), TeacherConfig)
    paid = load_config(Path("configs/teacher/extract_groq.yaml"), TeacherConfig)
    # Everything in the cache key matches, so a run can switch tiers without new calls.
    assert (paid.model, paid.params, paid.structured_output) == (
        free.model,
        free.params,
        free.structured_output,
    )
    assert paid.billed_price == Price(input=Decimal("0.33"), output=Decimal("0.71"))


def test_concurrent_calls_each_get_cached_and_logged(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    cfg = _cfg(tmp_path)
    teacher = Teacher(
        cfg,
        client=httpx.Client(transport=httpx.MockTransport(lambda r: _ok())),
        sleep=lambda _: None,
    )
    prompts = [[{"role": "user", "content": f"számla {i}"}] for i in range(40)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(teacher.complete, prompts))
    assert not any(r.cached for r in results)
    assert all(teacher.is_cached(p) for p in prompts)
    lines = cfg.cost_log.read_text(encoding="utf-8").splitlines()
    assert sorted(json.loads(s)["cache_key"] for s in lines) == sorted(r.cache_key for r in results)
    assert not list(cfg.cache_dir.rglob("*.tmp"))


def test_throttle_reserves_slots_across_callers(tmp_path: Path) -> None:
    sleeps: list[float] = []
    handler = Recorder(_ok("a"), _ok("b"), _ok("c"))
    client = httpx.Client(transport=httpx.MockTransport(handler))
    teacher = Teacher(
        _cfg(tmp_path, requests_per_minute=30),
        client=client,
        sleep=sleeps.append,
        clock=lambda: 0.0,
    )
    for i in range(3):  # three callers arriving at the same moment
        teacher.complete([{"role": "user", "content": str(i)}])
    assert sleeps == [pytest.approx(2.0), pytest.approx(4.0)]


def test_extra_fields_are_sent_and_part_of_the_cache_key(tmp_path: Path) -> None:
    handler = Recorder(_ok("{}"), _ok("{}"))
    teacher = _teacher(_cfg(tmp_path), handler)
    extra = {"response_format": {"type": "json_object"}}
    assert teacher.key(MESSAGES, extra) != teacher.key(MESSAGES)
    teacher.complete(MESSAGES, extra)
    sent = json.loads(handler.requests[0].content)
    assert sent["response_format"] == {"type": "json_object"}
    assert sent["temperature"] == 0.5
    assert teacher.is_cached(MESSAGES, extra)
    assert not teacher.is_cached(MESSAGES)
    assert teacher.complete(MESSAGES, extra).cached


@pytest.mark.parametrize("field", ["reasoning", "reasoning_content"])
def test_reasoning_is_kept_in_the_cache(tmp_path: Path, field: str) -> None:
    response = httpx.Response(
        200,
        json={
            "choices": [
                {"message": {"content": "{}", field: "Végösszeg..."}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        },
    )
    cfg = _cfg(tmp_path)
    teacher = _teacher(cfg, Recorder(response))
    key = teacher.complete(MESSAGES).cache_key
    record = json.loads((cfg.cache_dir / key[:2] / f"{key}.json").read_text(encoding="utf-8"))
    assert record["reasoning"] == "Végösszeg..."
    assert record["extra"] == {}


def test_schema_rejected_output_is_kept_as_the_answer(tmp_path: Path) -> None:
    rejected = httpx.Response(
        400,
        json={
            "error": {
                "message": "Generated JSON does not match the expected schema.",
                "type": "invalid_request_error",
                "code": "json_validate_failed",
                "failed_generation": '{"total_vat": null}',
            }
        },
    )
    cfg = _cfg(tmp_path)
    handler = Recorder(rejected)
    teacher = _teacher(cfg, handler)
    first = teacher.complete(MESSAGES)
    assert (first.text, first.finish_reason, first.cached) == (
        '{"total_vat": null}',
        "schema_rejected",
        False,
    )
    assert len(handler.requests) == 1  # not retried
    assert teacher.complete(MESSAGES).cached  # and not paid for again


@pytest.mark.parametrize(
    "body",
    [{"error": {"code": "other"}}, {"error": "text"}, {"no": "error"}, "not json"],
)
def test_other_400s_still_fail(tmp_path: Path, body: Any) -> None:
    response = (
        httpx.Response(400, text=body) if isinstance(body, str) else httpx.Response(400, json=body)
    )
    teacher = _teacher(_cfg(tmp_path), Recorder(response))
    with pytest.raises(TeacherError):
        teacher.complete(MESSAGES)


def test_schema_rejection_without_generation_keeps_an_empty_answer(tmp_path: Path) -> None:
    response = httpx.Response(400, json={"error": {"code": "json_validate_failed"}})
    teacher = _teacher(_cfg(tmp_path), Recorder(response))
    assert teacher.complete(MESSAGES).text == ""


def test_date_format_needs_structured_output(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="structured_output"):
        _cfg(tmp_path, date_format=True)
    assert _cfg(tmp_path, date_format=True, structured_output=True).date_format
