"""Provider-independent AI inference contracts (POL-WP-010). Standard library only.

Three adapter families share one interface:

    cfg = provider_from_env()            # reads POLSIA_PROVIDER / *_URL / *_MODEL / *_API_KEY
    req = cfg.build_request(messages, max_tokens=..., tools=...)  -> HttpRequest(method, url, headers, body)
    text = cfg.parse_response(raw_json)  -> {"text", "tool_calls", "usage"}
    for token in iter_stream(cfg, raw_lines): ...

A ``MockProvider`` implements the same interface deterministically, so the
backend, job runner and tests can exercise the whole pipeline without any
network access or spend. Nothing here makes a paid call by itself: live
providers are only contacted when an explicit URL/key is configured and a
caller performs the HTTP request.

Security rules enforced here: the provider URL must be http(s) and, unless
POLSIA_ALLOW_PRIVATE_PROVIDERS=1, must not target loopback/private addresses
(SSRF guard); the API key is only ever placed in an Authorization header built
here and is redacted from error strings.
"""
from __future__ import annotations

import ipaddress
import json
import os
import urllib.parse
from dataclasses import dataclass, field

PRIVATE_ALLOWED = os.environ.get("POLSIA_ALLOW_PRIVATE_PROVIDERS", "") == "1"


class ProviderError(RuntimeError):
    pass


@dataclass
class HttpRequest:
    method: str
    url: str
    headers: dict = field(default_factory=dict)
    body: bytes = b""


def _url_ok(url: str) -> bool:
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    host = p.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith(".local"):
        if not PRIVATE_ALLOWED:
            return False
    try:
        ip = ipaddress.ip_address(host)
        if (ip.is_private or ip.is_loopback or ip.is_link_local) and not PRIVATE_ALLOWED:
            return False
    except ValueError:
        pass
    return True


class Provider:
    name = "base"
    supports_tools = False

    def __init__(self, url: str, model: str, api_key: str = ""):
        if not _url_ok(url):
            raise ProviderError("provider URL rejected (must be public http(s); set POLSIA_ALLOW_PRIVATE_PROVIDERS=1 for local inference): " + url[:120])
        self.url = url.rstrip("/")
        self.model = model
        self._key = api_key

    # -- to implement --
    def build_request(self, messages: list[dict], max_tokens: int = 512, tools: list | None = None, stream: bool = True) -> HttpRequest:
        raise NotImplementedError

    def parse_response(self, raw) -> dict:
        raise NotImplementedError

    def parse_stream_line(self, line: str) -> str | None:
        raise NotImplementedError

    def redact(self, text: str) -> str:
        return text.replace(self._key, "***") if self._key else text


class OpenAICompatProvider(Provider):
    """OpenAI /chat/completions-compatible servers (OpenAI, OpenRouter, vLLM, LM Studio, …)."""
    name = "openai-compatible"
    supports_tools = True

    def build_request(self, messages, max_tokens=512, tools=None, stream=True):
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "stream": stream}
        if tools:
            body["tools"] = tools
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream" if stream else "application/json"}
        if self._key:
            headers["Authorization"] = "Bearer " + self._key
        return HttpRequest("POST", self.url + "/chat/completions", headers, json.dumps(body).encode())

    def parse_response(self, raw):
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        return {"text": msg.get("content") or "", "tool_calls": msg.get("tool_calls") or [],
                "usage": data.get("usage") or {}, "finish_reason": choice.get("finish_reason")}

    def parse_stream_line(self, line):
        line = line.strip()
        if not line or line.startswith(":"):
            return None
        if line.startswith("data:"):
            line = line[5:].strip()
        if line == "[DONE]":
            return None
        try:
            data = json.loads(line)
        except ValueError:
            return None
        delta = ((data.get("choices") or [{}])[0].get("delta") or {})
        return delta.get("content")


class OllamaProvider(Provider):
    name = "ollama"

    def build_request(self, messages, max_tokens=512, tools=None, stream=True):
        body = {"model": self.model, "messages": messages, "stream": stream, "options": {"num_predict": max_tokens}}
        if tools:
            body["tools"] = tools
        return HttpRequest("POST", self.url + "/api/chat", {"Content-Type": "application/json"}, json.dumps(body).encode())

    def parse_response(self, raw):
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
        msg = data.get("message") or {}
        return {"text": msg.get("content") or "", "tool_calls": msg.get("tool_calls") or [],
                "usage": {"prompt_eval_count": data.get("prompt_eval_count"), "eval_count": data.get("eval_count")},
                "finish_reason": data.get("done_reason")}

    def parse_stream_line(self, line):
        line = line.strip()
        if not line:
            return None
        try:
            data = json.loads(line)
        except ValueError:
            return None
        return (data.get("message") or {}).get("content")


class AnthropicProvider(Provider):
    name = "anthropic"
    supports_tools = True

    def build_request(self, messages, max_tokens=512, tools=None, stream=True):
        system = " ".join(m.get("content", "") for m in messages if m.get("role") == "system")
        convo = [m for m in messages if m.get("role") != "system"]
        body = {"model": self.model, "max_tokens": max_tokens, "messages": convo, "stream": stream}
        if system:
            body["system"] = system
        if tools:
            body["tools"] = tools
        headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
        if self._key:
            headers["x-api-key"] = self._key
        return HttpRequest("POST", self.url + "/v1/messages", headers, json.dumps(body).encode())

    def parse_response(self, raw):
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
        parts = data.get("content") or []
        text = "".join(p.get("text", "") for p in parts if p.get("type") == "text")
        tool_calls = [p for p in parts if p.get("type") == "tool_use"]
        return {"text": text, "tool_calls": tool_calls, "usage": data.get("usage") or {},
                "finish_reason": data.get("stop_reason")}

    def parse_stream_line(self, line):
        line = line.strip()
        if not line.startswith("data:"):
            return None
        try:
            data = json.loads(line[5:].strip())
        except ValueError:
            return None
        if data.get("type") == "content_block_delta":
            return (data.get("delta") or {}).get("text")
        return None


class MockProvider(Provider):
    """Deterministic local provider for tests and offline demos. Makes no network calls."""
    name = "mock"
    supports_tools = True

    def __init__(self, reply: str | None = None):
        super().__init__("https://mock.invalid", "mock-model", "")
        self.reply = reply

    def build_request(self, messages, max_tokens=512, tools=None, stream=True):
        return HttpRequest("POST", self.url + "/mock", {"Content-Type": "application/json"},
                           json.dumps({"messages": messages, "max_tokens": max_tokens}).encode())

    def parse_response(self, raw):
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
        last = (data.get("messages") or [{}])[-1].get("content", "")
        text = self.reply if self.reply is not None else "MOCK:" + str(last)[:120]
        return {"text": text, "tool_calls": [], "usage": {"total_tokens": max(1, len(text) // 4)}, "finish_reason": "stop"}

    def parse_stream_line(self, line):
        line = (line or "").strip()
        if not line.startswith("data:"):
            return None
        token = line[5:].strip()
        return None if token == "[DONE]" else token


def provider_from_env() -> Provider:
    """Build the configured provider. Default: MockProvider (no network, no spend)."""
    kind = os.environ.get("POLSIA_PROVIDER", "mock").strip().lower()
    if kind == "mock":
        return MockProvider()
    url = os.environ.get("POLSIA_PROVIDER_URL", "").strip()
    model = os.environ.get("POLSIA_PROVIDER_MODEL", "").strip() or "default"
    key = os.environ.get("POLSIA_PROVIDER_KEY", "").strip()
    if kind == "openai":
        return OpenAICompatProvider(url or "https://api.openai.com/v1", model, key)
    if kind == "ollama":
        return OllamaProvider(url or "http://127.0.0.1:11434", model)
    if kind == "anthropic":
        return AnthropicProvider(url or "https://api.anthropic.com", model, key)
    raise ProviderError("unknown POLSIA_PROVIDER: " + kind)


def budget_ok(usage_tokens: int, limit_tokens: int) -> bool:
    return usage_tokens <= limit_tokens
