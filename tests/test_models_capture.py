import asyncio
import base64
import json
import time

import pytest

from parachute.capture import Recorder, load
from parachute.models import AuthError, Decider, Reply, codex_token


def jwt(claims):
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"h.{body}.s"


def test_codex_token_reads_both_layouts(tmp_path):
    token = jwt({"exp": time.time() + 3600, "https://api.openai.com/auth": {"chatgpt_account_id": "acct"}})
    cli = tmp_path / "cli.json"
    cli.write_text(json.dumps({"tokens": {"access_token": token}}))
    hermes = tmp_path / "hermes.json"
    hermes.write_text(json.dumps({"providers": {"openai-codex": {"tokens": {"access_token": token}}}}))
    assert codex_token(str(cli)) == (token, "acct")
    assert codex_token(str(hermes)) == (token, "acct")


def test_expired_or_missing_sign_in_is_an_error_not_a_refresh(tmp_path):
    expired = tmp_path / "auth.json"
    expired.write_text(json.dumps({"tokens": {"access_token": jwt({"exp": 1})}}))
    before = expired.read_text()
    with pytest.raises(AuthError, match="expired"):
        codex_token(str(expired))
    assert expired.read_text() == before          # never written
    with pytest.raises(AuthError):
        codex_token(str(tmp_path / "missing.json"))


def test_request_bodies_for_both_wires(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    chat = Decider(api="openrouter", model="openai/gpt-6.1-terra")
    body = chat._body("sys", ["hello", b"\xff\xd8"], "low", None, None, 300)
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert body["max_tokens"] == 300 and body["response_format"] == {"type": "json_object"}
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    resp = Decider(api="openai")
    body = resp._body("sys", ["hello"], "none", "priority", "key1", 600)
    assert body["instructions"] == "sys" and body["reasoning"] == {"effort": "none"}
    assert body["service_tier"] == "priority" and body["prompt_cache_key"] == "key1"
    assert body["max_output_tokens"] == 600 and body["text"]["format"]["type"] == "json_object"


def test_usage_is_read_from_stream_events(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    d = Decider(api="openai")
    r = Reply()
    assert d._delta({"type": "response.output_text.delta", "delta": "{"}, r) == "{"
    d._delta({"type": "response.completed", "response": {"service_tier": "default", "usage": {
        "input_tokens": 100, "input_tokens_details": {"cached_tokens": 40}, "output_tokens": 9,
        "output_tokens_details": {"reasoning_tokens": 2}}}}, r)
    assert (r.usage.input, r.usage.cached, r.usage.output, r.usage.reasoning) == (100, 40, 9, 2)
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    c = Decider(api="openrouter", model="m")
    r = Reply()
    assert c._delta({"choices": [{"delta": {"content": "hi"}}]}, r) == "hi"
    c._delta({"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}, r)
    assert (r.usage.input, r.usage.output) == (5, 2)


def test_recorder_layout_and_duplicate_frames(tmp_path):
    clock = iter(range(1_797_400_000_000_000_000, 1_797_400_000_000_000_000 + 10**12, 10**6)).__next__
    rec = Recorder(tmp_path, "my task!", "run1", clock=clock)
    a = rec.frame(b"same", tab="ABCDEFGH123", url="https://en.wikipedia.org/wiki/Pizza", title="Pizza",
                  trigger="observe", step=1, text="hello")
    b = rec.frame(b"same", tab="ABCDEFGH123", url="https://en.wikipedia.org/wiki/Pizza", title="Pizza",
                  trigger="observe", step=2, text="hello")
    rec.event("action", step=1, x=3, y=4)
    rec.close()
    assert rec.path.parent.parent == tmp_path and rec.path.name.endswith("_my-task.jsonl")
    assert a["image"].endswith("_en.wikipedia.org_ABCDEFGH.jpg") and (rec.dir / a["image"]).read_bytes() == b"same"
    assert b["image"] is None and b["image_same_as"] == a["image"]
    rows = load(rec.path)
    assert [r["seq"] for r in rows] == [1, 2, 3] and rows[0]["text_chars"] == 5 and rows[2]["x"] == 3
    assert all(r["tool"] == "parachute" and r["v"] == 1 for r in rows)


def test_a_request_that_times_out_before_any_text_is_tried_once_more():
    import httpx

    from parachute.models import Decider, Reply
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("stuck", request=request)
        body = 'data: {"choices": [{"delta": {"content": "{\\"actions\\": []}"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    d = Decider(api="chat", base_url="http://model.test", model="m")
    d.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    reply = Reply()

    async def go():
        return "".join([x async for x in d.stream("i", ["p"], reply)])
    assert asyncio.run(go()) == '{"actions": []}' and len(calls) == 2


def test_a_second_failure_is_reported():
    import httpx

    from parachute.models import Decider, Reply
    d = Decider(api="chat", base_url="http://model.test", model="m")
    d.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503, text="busy")))

    async def go():
        return [x async for x in d.stream("i", ["p"], Reply())]
    try:
        asyncio.run(go())
        raise AssertionError("expected an error")
    except RuntimeError as e:
        assert "503" in str(e)


def test_codex_usage_limit_says_when_it_resets_and_is_not_retried():
    import httpx

    from parachute.models import Decider, Reply, UsageLimit
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429, json={"error": {"type": "usage_limit_reached", "message": "The usage limit has "
                                                   "been reached", "resets_in_seconds": 1500}})
    d = Decider(api="chat", base_url="http://model.test", model="m")
    d.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def go():
        return [x async for x in d.stream("i", ["p"], Reply())]
    try:
        asyncio.run(go())
        raise AssertionError("expected UsageLimit")
    except UsageLimit as e:
        assert "usage limit" in str(e) and "25 min" in str(e) and len(calls) == 1
