"""Decision APIs. Two wire formats cover them: OpenAI Responses (OpenAI, and ChatGPT sign-in through Codex) and
OpenAI-compatible Chat Completions (OpenRouter, vLLM, Ollama, LM Studio, and any other compatible server).

Every API streams text; the agent parses actions out of the stream as each line completes."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from . import __version__
from .cdp import SetupError

APIS = {
    # name: wire format, base URL, where the credential comes from
    "codex": {"wire": "responses", "base_url": "https://chatgpt.com/backend-api/codex", "auth": "codex"},
    "openai": {"wire": "responses", "base_url": "https://api.openai.com/v1", "key_env": "OPENAI_API_KEY"},
    "openrouter": {"wire": "chat", "base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY"},
    "chat": {"wire": "chat", "base_url": None, "key_env": "PARACHUTE_API_KEY"},
}


@dataclass
class Usage:
    input: int = 0          # all input tokens, cached included
    cached: int = 0
    output: int = 0
    reasoning: int = 0
    estimated: int = 0      # decisions whose usage was estimated because their stream was cut off

    def add(self, other: Usage):
        self.input += other.input
        self.cached += other.cached
        self.output += other.output
        self.reasoning += other.reasoning
        self.estimated += other.estimated


@dataclass
class Reply:
    """Filled in while a decision streams."""
    usage: Usage = field(default_factory=Usage)
    first_token_s: float | None = None
    total_s: float = 0.0
    text: str = ""
    tier: str | None = None


class AuthError(SetupError):
    pass


class UsageLimit(SetupError):
    """The plan's allowance is used up; trying again before it resets cannot work."""


class Retryable(RuntimeError):
    """A failure worth one more try: rate limit or server error."""


def resets_in(body: str) -> str:
    """' (resets in about N min)' from a usage-limit reply that says when, else ''."""
    try:
        err = json.loads(body).get("error", {})
    except ValueError:
        return ""
    secs = err.get("resets_in_seconds") or (err.get("resets_at") and err["resets_at"] - time.time())
    return f" (resets in about {max(1, round(secs / 60))} min)" if secs else ""


def codex_token(auth_file: str | None = None) -> tuple[str, str | None]:
    """The ChatGPT sign-in token Codex keeps, read only: Parachute never refreshes or writes a credential.

    Accepts the Codex CLI layout ({"tokens": {...}}) and a provider map ({"providers": {"openai-codex": {...}}})."""
    path = Path(auth_file or os.environ.get("PARACHUTE_CODEX_AUTH") or
                Path(os.environ.get("CODEX_HOME", "~/.codex")) / "auth.json").expanduser()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise AuthError(f"can't read Codex sign-in at {path}: run `codex login` first ({e})") from e
    tokens = data.get("tokens") or data.get("providers", {}).get("openai-codex", {}).get("tokens") or {}
    token = tokens.get("access_token")
    if not token:
        raise AuthError(f"no access token in {path}: run `codex login`")
    try:
        claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
    except (IndexError, ValueError):
        claims = {}
    if claims.get("exp") and claims["exp"] < time.time() + 60:
        raise AuthError(f"the Codex sign-in in {path} has expired: run any `codex` command to refresh it")
    account = claims.get("https://api.openai.com/auth", {}).get("chatgpt_account_id") or tokens.get("account_id")
    return token, account


class Decider:
    """Streams one decision from a model. parts: list of str (text) or bytes (a JPEG image)."""

    def __init__(self, api: str = "codex", model: str = "gpt-6.1-terra", base_url: str | None = None,
                 api_key: str | None = None, auth_file: str | None = None, extra: dict | None = None,
                 json_mode: bool = True):
        if api not in APIS:
            raise ValueError(f"unknown api {api!r}; choose from {', '.join(APIS)}")
        spec = APIS[api]
        self.api, self.model, self.wire = api, model, spec["wire"]
        self.base_url = (base_url or spec["base_url"] or "").rstrip("/")
        if not self.base_url:
            raise ValueError(f"--base-url is required for api {api!r}")
        self.headers = {"User-Agent": f"parachute/{__version__}", "Accept": "text/event-stream"}
        if spec.get("auth") == "codex":
            token, account = codex_token(auth_file)
            self.headers.update({"Authorization": f"Bearer {token}", "originator": "parachute"})
            if account:
                self.headers["ChatGPT-Account-ID"] = account
        else:
            key = api_key or os.environ.get(spec["key_env"])
            if key:
                self.headers["Authorization"] = f"Bearer {key}"
            elif api != "chat":
                raise AuthError(f"set {spec['key_env']} to use api {api!r}")
        self.extra = extra or {}
        self.json_mode = json_mode    # ask for a JSON object, so the reply ends when the object closes
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10), http2=False)

    async def aclose(self):
        await self.client.aclose()

    def _body(self, instructions: str, parts: list, effort: str | None, tier: str | None, cache_key: str | None,
              max_output: int | None = None):
        images = [p for p in parts if isinstance(p, bytes)]
        texts = [p for p in parts if isinstance(p, str)]
        data_urls = ["data:image/jpeg;base64," + base64.b64encode(b).decode() for b in images]
        if self.wire == "responses":
            content = [{"type": "input_text", "text": t} for t in texts]
            content += [{"type": "input_image", "image_url": u} for u in data_urls]
            body = {"model": self.model, "instructions": instructions, "stream": True, "store": False,
                    "input": [{"role": "user", "content": content}]}
            if effort:
                body["reasoning"] = {"effort": effort}
            if tier:
                body["service_tier"] = tier
            if cache_key:
                body["prompt_cache_key"] = cache_key
            if max_output:
                body["max_output_tokens"] = max_output
            if self.json_mode:
                body["text"] = {"format": {"type": "json_object"}}
        else:
            content = [{"type": "text", "text": t} for t in texts]
            content += [{"type": "image_url", "image_url": {"url": u}} for u in data_urls]
            body = {"model": self.model, "stream": True, "stream_options": {"include_usage": True},
                    "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": content}]}
            if effort:
                body["reasoning_effort"] = effort
            if max_output:
                body["max_tokens"] = max_output
            if self.json_mode:
                body["response_format"] = {"type": "json_object"}
        body.update(self.extra)
        return body

    async def stream(self, instructions: str, parts: list, reply: Reply, effort: str | None = None,
                     tier: str | None = None, cache_key: str | None = None,
                     max_output: int | None = None) -> AsyncGenerator[str, None]:
        """Yield text deltas; fills reply (usage, timings) as it goes."""
        path = "/responses" if self.wire == "responses" else "/chat/completions"
        body = self._body(instructions, parts, effort, tier, cache_key, max_output)
        t0 = time.perf_counter()
        for attempt in (1, 2):           # one retry for a request that fails before any text arrives
            try:
                async for delta in self._attempt(path, body, reply, t0):
                    yield delta
                break
            except (httpx.TransportError, Retryable) as e:
                if reply.text or attempt == 2:
                    raise RuntimeError(f"{self.api}: {type(e).__name__}: {e}"[:300]) from e
                await asyncio.sleep(0.5)
        reply.total_s = time.perf_counter() - t0

    async def _attempt(self, path: str, body: dict, reply: Reply, t0: float) -> AsyncGenerator[str, None]:
        async with self.client.stream("POST", self.base_url + path, json=body, headers=self.headers) as r:
            if r.status_code != 200:
                body = detail = (await r.aread()).decode(errors="replace")[:600]
                try:                          # the API's own one-line message, when it sends one
                    err = json.loads(detail).get("error", {})
                    detail = f"{err.get('code') or err.get('type')}: {err.get('message')}" if err else detail
                except ValueError:
                    pass
                if r.status_code == 401 and self.api == "codex":
                    raise AuthError(f"codex refused the sign-in ({detail}); a newer sign-in elsewhere can replace "
                                    "it: run any `codex` command, or pass --auth-file with a current one")
                if r.status_code == 429 and "usage_limit" in body:
                    raise UsageLimit(f"the {self.api} usage limit is reached{resets_in(body)}: wait for it to "
                                     "reset, or pass another --api")
                if r.status_code in (429, 500, 502, 503, 504):
                    raise Retryable(f"{r.status_code}: {detail}")
                raise RuntimeError(f"{self.api} {r.status_code}: {detail}")
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                ev = json.loads(data)
                delta = self._delta(ev, reply)
                if delta:
                    if reply.first_token_s is None:
                        reply.first_token_s = time.perf_counter() - t0
                    reply.text += delta
                    yield delta

    def _delta(self, ev: dict, reply: Reply) -> str:
        if self.wire == "responses":
            kind = ev.get("type")
            if kind == "response.output_text.delta":
                return ev.get("delta", "")
            if kind in ("response.completed", "response.incomplete"):
                resp = ev.get("response", {})
                u = resp.get("usage") or {}
                reply.usage = Usage(input=u.get("input_tokens", 0),
                                    cached=(u.get("input_tokens_details") or {}).get("cached_tokens", 0),
                                    output=u.get("output_tokens", 0),
                                    reasoning=(u.get("output_tokens_details") or {}).get("reasoning_tokens", 0))
                reply.tier = resp.get("service_tier")
            if kind in ("response.failed", "error"):
                raise RuntimeError(f"{self.api} error: {json.dumps(ev)[:600]}")
            return ""
        u = ev.get("usage")
        if u:
            reply.usage = Usage(input=u.get("prompt_tokens", 0),
                                cached=(u.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
                                output=u.get("completion_tokens", 0),
                                reasoning=(u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0))
        choices = ev.get("choices") or []
        return (choices[0].get("delta") or {}).get("content") or "" if choices else ""
