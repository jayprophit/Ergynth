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
import socket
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


def _is_local_url(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local")


def _scheme_ok(url: str) -> bool:
    """POL-F055: remote providers must use HTTPS (credentials travel in headers)."""
    scheme = urllib.parse.urlparse(url).scheme
    if scheme == "https":
        return True
    return scheme == "http" and PRIVATE_ALLOWED and _is_local_url(url)


def resolve_public_host(host: str) -> list[str]:
    """Resolve a hostname and require every answer to be public (POL-F054)."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ProviderError("cannot resolve provider host: " + host) from exc
    out = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified or ip.is_multicast:
            raise ProviderError("provider host resolves to a private address: " + host)
        out.append(str(ip))
    if not out:
        raise ProviderError("provider host did not resolve: " + host)
    return out


class Provider:
    name = "base"
    supports_tools = False

    def __init__(self, url: str, model: str, api_key: str = ""):
        if not _url_ok(url):
            raise ProviderError("provider URL rejected (must be public http(s); set POLSIA_ALLOW_PRIVATE_PROVIDERS=1 for local inference): " + url[:120])
        if not _scheme_ok(url):
            raise ProviderError("remote provider URLs must use https (plain http is only allowed for local inference with POLSIA_ALLOW_PRIVATE_PROVIDERS=1)")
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


# --------------------------------------------------------------------------
# Transport, provenance, budgets and streamed tool calls (POL-F054…F061)
# --------------------------------------------------------------------------

def provenance(provider) -> dict:
    """Every inference result carries explicit provenance (POL-F061)."""
    if isinstance(provider, MockProvider):
        return {"provider": "mock", "kind": "mock", "simulated": True}
    if _is_local_url(provider.url) or isinstance(provider, OllamaProvider) and _is_local_url(provider.url):
        return {"provider": provider.name, "kind": "local", "simulated": False}
    return {"provider": provider.name, "kind": "external", "simulated": False}


def preflight(provider) -> None:
    """DNS/SSRF validation before any live request (POL-F054)."""
    if isinstance(provider, MockProvider):
        return
    host = (urllib.parse.urlparse(provider.url).hostname or "")
    if PRIVATE_ALLOWED and _is_local_url(provider.url):
        return
    resolve_public_host(host)


def _live_enabled() -> bool:
    return os.environ.get("POLSIA_LIVE_INFERENCE", "") == "1"


def execute(provider, req: HttpRequest, timeout: float = 60.0, max_bytes: int = 2_000_000,
            signal=None, opener=None):
    """Perform a provider HTTP request with hard limits (POL-F060).

    * refuses unless POLSIA_LIVE_INFERENCE=1 (no accidental paid calls);
    * DNS preflight (POL-F054); HTTPS enforced at construction;
    * wall-clock deadline (timeout), response size cap, cancellation callback;
    * errors are redacted (POL-F059).
    Raises ProviderError on any violation.
    """
    if isinstance(provider, MockProvider):
        raise ProviderError("MockProvider makes no network calls")
    if not _live_enabled():
        raise ProviderError("live inference is disabled (set POLSIA_LIVE_INFERENCE=1 to allow real provider calls)")
    preflight(provider)
    import urllib.request
    import urllib.error
    if signal is not None and signal():
        raise ProviderError("cancelled")
    request = urllib.request.Request(req.url, data=req.body, method=req.method, headers=req.headers)
    do_open = opener or urllib.request.urlopen
    try:
        try:
            resp = do_open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            body = exc.read(max_bytes)[:2000] if hasattr(exc, "read") else b""
            raise ProviderError(provider.redact("provider HTTP %s: %s" % (exc.code, body.decode("utf8", "replace")[:300]))) from exc
        with resp:
            raw = resp.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ProviderError("provider response exceeded %d bytes" % max_bytes)
        if signal is not None and signal():
            raise ProviderError("cancelled")
        return raw
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError(provider.redact(type(exc).__name__ + ": " + str(exc)[:200])) from exc


class StreamCollector:
    """Reassembles streamed text, tool calls, usage and finish reason (POL-F057/058).

    Normalised result: {"text", "tool_calls": [{id, name, arguments}], "usage",
    "finish_reason"} where ``arguments`` is the raw JSON string sent by the model.
    """

    def __init__(self, provider):
        self.provider = provider
        self.text = []
        self.tools = {}
        self.usage = {}
        self.finish_reason = None
        self.events = 0

    def feed(self, line: str):
        line = (line or "").strip()
        if not line or line.startswith(":"):
            return ""
        name = self.provider.name
        if name == "openai-compatible":
            data = line[5:].strip() if line.startswith("data:") else line
            if data == "[DONE]":
                return ""
            try:
                obj = json.loads(data)
            except ValueError:
                return ""
            if obj.get("usage"):
                self.usage = obj["usage"]
            choice = (obj.get("choices") or [{}])[0]
            if choice.get("finish_reason"):
                self.finish_reason = choice["finish_reason"]
            delta = choice.get("delta") or {}
            for tc in delta.get("tool_calls") or []:
                idx = tc.get("index", len(self.tools))
                slot = self.tools.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] += fn["name"]
                if fn.get("arguments"):
                    slot["arguments"] += fn["arguments"]
            piece = delta.get("content") or ""
            if piece:
                self.text.append(piece)
            self.events += 1
            return piece
        if name == "anthropic":
            if not line.startswith("data:"):
                return ""
            try:
                obj = json.loads(line[5:].strip())
            except ValueError:
                return ""
            kind = obj.get("type")
            if kind == "message_start":
                self.usage.update((obj.get("message") or {}).get("usage") or {})
            elif kind == "content_block_start":
                block = obj.get("content_block") or {}
                if block.get("type") == "tool_use":
                    self.tools[obj.get("index", len(self.tools))] = {"id": block.get("id", ""), "name": block.get("name", ""), "arguments": ""}
            elif kind == "content_block_delta":
                delta = obj.get("delta") or {}
                if delta.get("type") == "text_delta":
                    self.text.append(delta.get("text") or "")
                    return delta.get("text") or ""
                if delta.get("type") == "input_json_delta":
                    slot = self.tools.setdefault(obj.get("index", 0), {"id": "", "name": "", "arguments": ""})
                    slot["arguments"] += delta.get("partial_json") or ""
            elif kind == "message_delta":
                if (obj.get("delta") or {}).get("stop_reason"):
                    self.finish_reason = obj["delta"]["stop_reason"]
                if obj.get("usage"):
                    self.usage.update(obj["usage"])
            return ""
        if name == "ollama":
            try:
                obj = json.loads(line)
            except ValueError:
                return ""
            piece = (obj.get("message") or {}).get("content") or ""
            if obj.get("done"):
                self.finish_reason = obj.get("done_reason") or "stop"
                if obj.get("eval_count"):
                    self.usage = {"eval_count": obj.get("eval_count"), "prompt_eval_count": obj.get("prompt_eval_count")}
            if piece:
                self.text.append(piece)
            return piece
        # MockProvider: "data: token" lines
        piece = self.provider.parse_stream_line(line) or ""
        if piece:
            self.text.append(piece)
        return piece

    def result(self) -> dict:
        return {"text": "".join(self.text),
                "tool_calls": [self.tools[k] for k in sorted(self.tools)],
                "usage": self.usage, "finish_reason": self.finish_reason,
                "events": self.events}


def infer(provider, messages: list[dict], max_tokens: int = 512, tenant_id: str | None = None,
          conn=None, timeout: float = 60.0) -> dict:
    """One non-streaming inference through a provider adapter.

    MockProvider runs locally (no network, result labelled simulated). Any live
    provider additionally requires POLSIA_LIVE_INFERENCE=1 and, when ``conn``
    and ``tenant_id`` are given, an atomic token-budget reservation (POL-F056).
    """
    prov = provenance(provider)
    req = provider.build_request(messages, max_tokens=max_tokens, stream=False)
    reserved = 0
    if isinstance(provider, MockProvider):
        raw = req.body
    else:
        if tenant_id and conn is not None:
            if not budget_ok(0, 1) or not __import__("server.jobs", fromlist=["jobs"]).budget_reserve(conn, tenant_id, max_tokens):
                raise ProviderError("tenant token budget exceeded")
            reserved = max_tokens
        raw = execute(provider, req, timeout=timeout)
    out = provider.parse_response(raw)
    out["provenance"] = prov
    if reserved and tenant_id and conn is not None:
        used = int((out.get("usage") or {}).get("total_tokens") or reserved)
        __import__("server.jobs", fromlist=["jobs"]).budget_settle(conn, tenant_id, reserved, min(used, reserved))
    return out
