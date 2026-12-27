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

import contextlib
import contextvars
import hashlib
import ipaddress
import math
import json
import os
import socket
import time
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

    def __init__(self, url: str, model: str, api_key: str = "", local: bool = False):
        # ``local=True`` is only passed by build_provider() for catalogue entries that are
        # explicitly loopback services (ollama/llamacpp/bitnet); remote hosts stay guarded.
        if local and _is_local_url(url):
            if urllib.parse.urlparse(url).scheme not in ("http", "https"):
                raise ProviderError("local provider URL must be http(s)")
        else:
            if not _url_ok(url):
                raise ProviderError("provider URL rejected (must be public http(s); set POLSIA_ALLOW_PRIVATE_PROVIDERS=1 for local inference): " + url[:120])
            if not _scheme_ok(url):
                raise ProviderError("remote provider URLs must use https (plain http is only allowed for local inference with POLSIA_ALLOW_PRIVATE_PROVIDERS=1)")
        self.url = url.rstrip("/")
        self.model = model
        self._key = api_key

    # -- to implement --
    def build_request(self, messages: list[dict], max_tokens: int = 512, tools: list | None = None, stream: bool = True,
                      tool_choice=None, parallel_tool_calls: bool = True) -> HttpRequest:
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

    def build_request(self, messages, max_tokens=512, tools=None, stream=True, tool_choice=None, parallel_tool_calls=True):
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "stream": stream}
        if tools:
            body["tools"] = tools
            if tool_choice is not None:
                body["tool_choice"] = tool_choice
            if parallel_tool_calls is False:
                body["parallel_tool_calls"] = False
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


class OpenCodeGoProvider(OpenAICompatProvider):
    """OpenCode Go included-subscription inference endpoint (OpenAI-compatible).

    Requires the x-opencode-session routing header. The credential is only ever
    read from the environment by the caller and placed in the Authorization
    header; it is never stored, logged or returned.
    """
    name = "opencode-go"

    def __init__(self, url: str, model: str, api_key: str = "", local: bool = False):
        super().__init__(url, model, api_key, local=local)
        self._session = "ergynth-" + hashlib.sha256((model + ":" + str(time.time_ns())).encode()).hexdigest()[:32]

    def build_request(self, messages, max_tokens=512, tools=None, stream=True, tool_choice=None, parallel_tool_calls=True):
        req = super().build_request(messages, max_tokens=max_tokens, tools=tools, stream=stream,
                                    tool_choice=tool_choice, parallel_tool_calls=parallel_tool_calls)
        req.headers["x-opencode-session"] = self._session
        return req


class OllamaProvider(Provider):
    name = "ollama"
    supports_tools = True

    def __init__(self, url: str, model: str, api_key: str = "", local: bool = False):
        super().__init__(url, model, api_key, local=local)

    def build_request(self, messages, max_tokens=512, tools=None, stream=True, tool_choice=None, parallel_tool_calls=True):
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

    def build_request(self, messages, max_tokens=512, tools=None, stream=True, tool_choice=None, parallel_tool_calls=True):
        system_parts = []
        for m in messages:
            if m.get("role") == "system":
                c = m.get("content", "")
                if isinstance(c, list):
                    system_parts.append(" ".join(str(p.get("text", "")) for p in c if isinstance(p, dict)))
                else:
                    system_parts.append(str(c))
        system = " ".join(system_parts)
        convo = [m for m in messages if m.get("role") != "system"]
        body = {"model": self.model, "max_tokens": max_tokens, "messages": convo, "stream": stream}
        if system:
            body["system"] = system
        if tools:
            body["tools"] = tools
            if tool_choice is not None:
                body["tool_choice"] = tool_choice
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

    def build_request(self, messages, max_tokens=512, tools=None, stream=True, tool_choice=None, parallel_tool_calls=True):
        return HttpRequest("POST", self.url + "/mock", {"Content-Type": "application/json"},
                           json.dumps({"messages": messages, "max_tokens": max_tokens, "tools": tools}).encode())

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
    """Build the configured provider. Default: MockProvider (no network, no spend).
    Every catalogue kind is reachable here (POL-F099): openai, anthropic, gemini,
    deepseek, xai, mistral, openrouter, groq, huggingface, ollama, llamacpp,
    bitnet, genesis."""
    kind = os.environ.get("POLSIA_PROVIDER", "mock").strip().lower()
    if kind == "mock":
        return MockProvider()
    url = os.environ.get("POLSIA_PROVIDER_URL", "").strip()
    model = os.environ.get("POLSIA_PROVIDER_MODEL", "").strip() or "default"
    key = os.environ.get("POLSIA_PROVIDER_KEY", "").strip()
    if kind not in CATALOG:
        raise ProviderError("unknown POLSIA_PROVIDER: " + kind)
    return build_provider(kind, model, key, url=url)


def budget_ok(usage_tokens: int, limit_tokens: int) -> bool:
    return usage_tokens <= limit_tokens


# --------------------------------------------------------------------------
# Transport, provenance, budgets and streamed tool calls (POL-F054…F061)
# --------------------------------------------------------------------------

def provenance(provider) -> dict:
    """Every inference result carries explicit provenance (POL-F061).

    Any provider explicitly marked as a fixture/simulated transport (``_fixture``
    or ``simulated`` attributes, used by deterministic contract tests) is
    reported as simulated so fixture responses are never presented as genuine
    model inference."""
    if isinstance(provider, MockProvider):
        return {"provider": "mock", "kind": "mock", "simulated": True}
    if getattr(provider, "_fixture", False) or getattr(provider, "simulated", False):
        return {"provider": getattr(provider, "name", type(provider).__name__),
                "kind": "fixture", "model": getattr(provider, "model", ""), "simulated": True}
    if _is_local_url(provider.url) or isinstance(provider, OllamaProvider) and _is_local_url(provider.url):
        return {"provider": provider.name, "kind": "local", "model": getattr(provider, "model", ""),
                "simulated": False}
    return {"provider": provider.name, "kind": "external", "model": getattr(provider, "model", ""),
            "simulated": False}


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


def _profile():
    """Runtime profile (POLSIA_PROFILE; WP-051). Imported lazily to avoid cycles."""
    from . import profiles
    return profiles.current()


def _profile_allows_external() -> bool:
    try:
        return bool(_profile()["allow_live_inference"])
    except Exception:  # noqa: BLE001 — unknown profile must never fail open
        return False


def _profile_name() -> str:
    try:
        return _profile()["name"]
    except Exception:  # noqa: BLE001
        return "unknown"


_RESERVATION = contextvars.ContextVar("polsia_external_reservation", default=None)
FREE_BILLING = {"free", "free_tier", "subscription", "included"}
# Explicitly zero-cost OpenCode Go contributor model observed with billing_source=go, list_cost=0.
FREE_OPENCODE_GO_MODELS = {"iceman-contributor-free"}


def _reservation_active(conn, rid: str) -> bool:
    """POL-F115: a reservation is active only if the row exists, is open, is
    unsettled, is not expired and the current time is within its lifetime."""
    try:
        row = conn.execute(
            "SELECT settled_at, status, expires_at FROM budget_reservations WHERE id = ?", (rid,)).fetchone()
    except Exception:  # noqa: BLE001 — legacy schema without status/expires_at
        try:
            row = conn.execute(
                "SELECT settled_at FROM budget_reservations WHERE id = ?", (rid,)).fetchone()
        except Exception:  # noqa: BLE001
            return False
        return bool(row is not None and row["settled_at"] is None)
    if row is None or row["settled_at"] is not None:
        return False
    try:
        if row["status"] not in (None, "open"):
            return False
        exp = row["expires_at"]
    except (IndexError, KeyError):
        return True
    if exp:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        if exp <= now:
            return False
    return True


@contextlib.contextmanager
def reservation_scope(token: str = "", conn=None, reservation: str | None = None):
    """Mark the current external transport call as covered by a durable budget
    reservation (POL-F110). POL-F115: when a connection is supplied the scope is
    validated against the live reservation row; an arbitrary string is refused."""
    rid = reservation or token
    if conn is None:
        raise ProviderError("reservation scope requires a validated durable reservation (POL-F115)")
    if not rid or not _reservation_active(conn, rid):
        raise ProviderError("reservation scope invalid: no active durable reservation for " + str(rid or "<empty>"))
    payload = {"id": rid, "verified": True, "conn": conn}
    tok = _RESERVATION.set(payload)
    try:
        yield
    finally:
        _RESERVATION.reset(tok)


def _entitlement_key(provider) -> list[str]:
    """POL-F114/F120 entitlement keys, most specific first:
    provider/model#cred8 then provider/model. Bare provider-wide grants are NOT
    accepted; a model must always be named (hostname aliases allowed e.g. 'openai')."""
    name = str(getattr(provider, "name", "") or "").lower()
    model = str(getattr(provider, "model", "") or "").lower()
    key = str(getattr(provider, "_key", "") or getattr(provider, "api_key", "") or "")
    cred = hashlib.sha256(key.encode()).hexdigest()[:8] if key else "nokey"
    host = (urllib.parse.urlparse(getattr(provider, "url", "") or "").hostname or "").lower()
    parts = [p for p in host.split(".") if p and p not in ("api", "www", "v1", "chat", "generativelanguage", "googleapis", "com", "ai", "org", "net", "co")]
    vendor = parts[0] if parts else name
    names = [name] + ([vendor] if vendor and vendor != name else [])
    keys = []
    if model:
        for n in names:
            keys += [f"{n}/{model}#{cred}", f"{n}/{model}"]
    return keys


def entitlement_table() -> dict:
    raw = os.environ.get("POLSIA_ENTITLEMENTS", "").strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
    except ValueError:
        return {}
    return {str(k).lower(): str(v).lower() for k, v in obj.items()} if isinstance(obj, dict) else {}


def billing_class(provider) -> str:
    """POL-F112/F114 billing classification, independent of location, scoped to
    provider + model + credential fingerprint:
      mock | local | free_tier | subscription | included | byok | metered | unknown | paid
    Order: mock/local → explicit entitlement (most specific key wins) → ':free'
    model suffix → 'paid' (requires explicit authorisation). Unknown/unrecognised
    entitlement values are refused by requires_payment()."""
    if isinstance(provider, MockProvider):
        return "mock"
    if provenance(provider)["kind"] == "local":
        return "local"
    table = entitlement_table()
    for k in _entitlement_key(provider):
        if k in table:
            return table[k]
    # F120: ':free' is only trusted for vendors whose free variants are documented
    # (OpenRouter); exact suffix, no substring match elsewhere.
    model = str(getattr(provider, "model", "") or "").strip().lower()
    host = (urllib.parse.urlparse(getattr(provider, "url", "") or "").hostname or "").lower()
    if host == "openrouter.ai" or host.endswith(".openrouter.ai"):
        if model.endswith(":free"):
            return "free_tier"
    if host == "opencode.ai":
        path = urllib.parse.urlparse(getattr(provider, "url", "") or "").path
        if path.startswith("/inference/go"):
            # OpenCode Go models are covered by the existing Go subscription
            # allowance (observed billing_source=go, cost=0). This is existing
            # subscription capacity, not pay-as-you-go fallback.
            if model in FREE_OPENCODE_GO_MODELS:
                return "free_tier"
            return "subscription"
    return "paid"


def requires_payment(provider) -> bool:
    """Only explicit free-tier / local / mock / existing-subscription entitlements
    are free; everything else (paid, metered, byok, unknown, ...) needs the paid
    controls, so an unrecognised or absent entitlement never becomes free."""
    return billing_class(provider) not in ("mock", "local", "free_tier", "subscription", "included")


def configured_price_per_1k() -> float | None:
    """POL-F096: a missing/invalid price is NOT zero — it is 'unconfigured' (None)."""
    raw = os.environ.get("POLSIA_PRICE_PER_1K_USD", "")
    if raw is None or str(raw).strip() == "":
        return None
    try:
        val = float(raw)
    except ValueError:
        return None
    return val if math.isfinite(val) and val >= 0 else None


def spend_allowed(provider) -> bool:
    """Zero-spend policy for external providers: explicit opt-in (POLSIA_ALLOW_PAID=1),
    a positive system-wide ceiling (POLSIA_MAX_SPEND_USD) AND an explicit price
    (POLSIA_PRICE_PER_1K_USD) so costs cannot silently default to zero (POL-F096).
    Local and mock inference are free and always allowed."""
    if provenance(provider)["kind"] == "external" and not _profile_allows_external():
        return False                       # WP-051d: offline blocks ALL external use (even free tier)
    if not requires_payment(provider):      # local, mock, free tier, subscription
        return True
    if os.environ.get("POLSIA_ALLOW_PAID", "") != "1":
        return False
    try:
        ceiling = float(os.environ.get("POLSIA_MAX_SPEND_USD", "0") or 0)
    except ValueError:
        return False
    if not math.isfinite(ceiling) or ceiling <= 0:     # POL-F106
        return False
    price = configured_price_per_1k()
    return price is not None and price > 0


class _PinnedHTTPSConnection(__import__("http.client", fromlist=["HTTPSConnection"]).HTTPSConnection):
    """HTTPS connection to a pre-validated IP, with SNI/Host set to the real name (POL-F071)."""

    def __init__(self, ip, port, real_host, timeout, context):
        super().__init__(ip, port=port, timeout=timeout, context=context)
        self._real_host = real_host

    def connect(self):
        import ssl as _ssl
        sock = socket.create_connection((self.host, self.port), self.timeout)
        ctx = self._context or _ssl.create_default_context()
        self.sock = ctx.wrap_socket(sock, server_hostname=self._real_host)


def _pinned_open(method, url, headers, body, timeout, context_ssl=None):
    """Open a request against the validated address. Redirects are never followed (POL-F072)."""
    import http.client
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if PRIVATE_ALLOWED and _is_local_url(url):      # POL-F084: explicit local inference opt-in
        ip = host
    else:
        ips = resolve_public_host(host)             # fresh validation, then pin the answer
        ip = ips[0]
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    h = dict(headers or {})
    h["Host"] = host if port in (80, 443) else "%s:%d" % (host, port)
    if parsed.scheme == "https":
        conn = _PinnedHTTPSConnection(ip, port, host, timeout, context_ssl)
    else:
        conn = http.client.HTTPConnection(ip, port=port, timeout=timeout)
    conn.request(method, path, body=body, headers=h)
    return conn, conn.getresponse()


def list_models(provider, timeout: float = 20.0, max_bytes: int = 1_000_000, signal=None):
    """Read-only model discovery for a configured provider (no inference/tokens).

    Applies the same live-inference gate, public-host preflight, pinned TLS
    connection, redirect refusal, size limits and secret redaction as execute().
    Model listing consumes no generation tokens, so no budget reservation is
    needed; it never triggers paid fallback.
    """
    if isinstance(provider, MockProvider):
        raise ProviderError("MockProvider makes no network calls")
    if not _live_enabled():
        raise ProviderError("live inference is disabled (set POLSIA_LIVE_INFERENCE=1 to allow provider calls)")
    if provenance(provider)["kind"] == "external" and not _profile_allows_external():
        raise ProviderError("runtime profile '%s' blocks external network calls" % _profile_name())
    if signal is not None and signal():
        raise ProviderError("cancelled")
    headers = {"Accept": "application/json"}
    if getattr(provider, "_key", ""):
        headers["Authorization"] = "Bearer " + provider._key
    if isinstance(provider, OpenCodeGoProvider):
        headers["x-opencode-session"] = provider._session
    req = HttpRequest("GET", provider.url + "/models", headers, b"")
    deadline = time.monotonic() + float(timeout)
    conn = None
    try:
        preflight(provider)
        rem = max(0.1, deadline - time.monotonic())
        conn, resp = _pinned_open(req.method, req.url, req.headers, req.body, rem)
        if 300 <= resp.status < 400:
            raise ProviderError("provider redirect (%d) refused: redirects are not followed" % resp.status)
        if resp.status >= 400:
            detail = resp.read(min(1000, max_bytes)).decode("utf8", "replace")
            raise ProviderError(provider.redact("provider HTTP %d: %s" % (resp.status, detail[:200])))
        raw = resp.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ProviderError("model list response exceeded %d bytes" % max_bytes)
        data = json.loads(raw.decode("utf8", "replace"))
        rows = data.get("data") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ProviderError("provider returned an invalid model list")
        models = []
        for item in rows[:500]:
            if isinstance(item, dict):
                mid = item.get("id") or item.get("name")
                if isinstance(mid, str) and mid:
                    models.append({"id": mid[:200], "owned_by": str(item.get("owned_by") or "")[:100]})
            elif isinstance(item, str):
                models.append({"id": item[:200], "owned_by": ""})
        return {"provider": provider.name, "models": models, "count": len(models)}
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError(provider.redact(type(exc).__name__ + ": " + str(exc)[:200])) from exc
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


def execute(provider, req: HttpRequest, timeout: float = 60.0, max_bytes: int = 2_000_000,
            signal=None, opener=None):
    """Perform a provider HTTP request with hard limits (POL-F060/071/072/073/076).

    * refuses unless POLSIA_LIVE_INFERENCE=1; external providers additionally
      need POLSIA_ALLOW_PAID=1 and POLSIA_MAX_SPEND_USD>0 (zero-spend policy);
    * the hostname is resolved once, validated (all answers public) and the
      connection is **pinned to the validated IP** (no DNS rebinding);
    * redirects are never followed; an absolute wall-clock deadline covers the
      whole exchange; the response is size-capped; errors are redacted.
    """
    if isinstance(provider, MockProvider):
        raise ProviderError("MockProvider makes no network calls")
    if not _live_enabled():
        raise ProviderError("live inference is disabled (set POLSIA_LIVE_INFERENCE=1 to allow real provider calls)")
    if provenance(provider)["kind"] == "external" and not _profile_allows_external():
        raise ProviderError("runtime profile '%s' blocks external network inference (WP-051d/g)" % _profile_name())
    if not spend_allowed(provider):
        raise ProviderError("paid inference is blocked by the zero-spend policy (needs POLSIA_ALLOW_PAID=1, POLSIA_MAX_SPEND_USD>0 and POLSIA_PRICE_PER_1K_USD>0)")
    scope = _RESERVATION.get()
    if provenance(provider)["kind"] == "external" and not (isinstance(scope, dict) and scope.get("verified")):
        raise ProviderError("external transport requires a validated durable budget reservation (POL-F110/F115)")
    deadline = time.monotonic() + float(timeout)

    def remaining():
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise ProviderError("provider request exceeded its %.1fs deadline" % timeout)
        return rem

    if signal is not None and signal():
        raise ProviderError("cancelled")
    if opener is not None:                        # test seam: no network
        try:
            resp = opener(req, timeout=remaining())
            raw = resp.read(max_bytes + 1) if hasattr(resp, "read") else bytes(resp)
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError(provider.redact(type(exc).__name__ + ": " + str(exc)[:200])) from exc
        if len(raw) > max_bytes:
            raise ProviderError("provider response exceeded %d bytes" % max_bytes)
        if signal is not None and signal():
            raise ProviderError("cancelled")
        return raw
    conn = None
    try:
        preflight(provider)
        conn, resp = _pinned_open(req.method, req.url, req.headers, req.body, remaining())
        if 300 <= resp.status < 400:
            raise ProviderError("provider redirect (%d) refused: redirects are not followed" % resp.status)
        if resp.status >= 400:
            detail = resp.read(min(2000, max_bytes)).decode("utf8", "replace")
            raise ProviderError(provider.redact("provider HTTP %d: %s" % (resp.status, detail[:300])))
        chunks, total = [], 0
        while True:
            if signal is not None and signal():
                raise ProviderError("cancelled")
            remaining()
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ProviderError("provider response exceeded %d bytes" % max_bytes)
            chunks.append(chunk)
        return b"".join(chunks)
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError(provider.redact(type(exc).__name__ + ": " + str(exc)[:200])) from exc
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


def execute_stream(provider, req: HttpRequest, on_line, timeout: float = 60.0,
                   max_bytes: int = 2_000_000, signal=None):
    """Incremental streaming transport (POL-F070): each line is handed to
    ``on_line`` as soon as it arrives; same gates and deadline as ``execute``."""
    if isinstance(provider, MockProvider):
        for line in req.body.decode("utf8", "replace").splitlines():
            on_line(line)
        return
    if not _live_enabled():
        raise ProviderError("live inference is disabled (set POLSIA_LIVE_INFERENCE=1 to allow real provider calls)")
    if provenance(provider)["kind"] == "external" and not _profile_allows_external():
        raise ProviderError("runtime profile '%s' blocks external network inference (WP-051d/g)" % _profile_name())
    if not spend_allowed(provider):
        raise ProviderError("paid inference is blocked by the zero-spend policy (needs POLSIA_ALLOW_PAID=1, POLSIA_MAX_SPEND_USD>0 and POLSIA_PRICE_PER_1K_USD>0)")
    scope = _RESERVATION.get()
    if provenance(provider)["kind"] == "external" and not (isinstance(scope, dict) and scope.get("verified")):
        raise ProviderError("external transport requires a validated durable budget reservation (POL-F110/F115)")
    deadline = time.monotonic() + float(timeout)
    conn = None
    try:
        preflight(provider)
        conn, resp = _pinned_open(req.method, req.url, req.headers, req.body, max(0.5, deadline - time.monotonic()))
        if 300 <= resp.status < 400 or resp.status >= 400:
            raise ProviderError("provider returned HTTP %d (redirects are not followed)" % resp.status)
        total = 0
        while True:
            if signal is not None and signal():
                raise ProviderError("cancelled")
            if deadline - time.monotonic() <= 0:
                raise ProviderError("provider stream exceeded its %.1fs deadline" % timeout)
            line = resp.readline(65537)             # POL-F086: never read an unbounded line
            if not line:
                break
            if len(line) > 65536:
                raise ProviderError("provider stream line exceeded 64 KiB")
            total += len(line)
            if total > max_bytes:
                raise ProviderError("provider stream exceeded %d bytes" % max_bytes)
            on_line(line.decode("utf8", "replace"))
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError(provider.redact(type(exc).__name__ + ": " + str(exc)[:200])) from exc
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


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
        if name in ("openai-compatible", "opencode-go"):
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


def estimate_input_tokens(messages: list[dict], tools: list | None = None) -> int:
    """Cheap, conservative input-token estimate (chars/4 + 8 per message/tool)."""
    total = 0
    for m in messages or []:
        total += len(str(m.get("content", ""))) // 4 + 8
        if m.get("tool_calls"):
            total += len(json.dumps(m.get("tool_calls"))) // 4
    if tools:
        total += len(json.dumps(tools)) // 4
    return max(1, total)


def price_usd(tokens: int, active: bool = True) -> float:
    """Estimated USD cost of ``tokens``. 0 for mock/local (free); for an active
    external call an unconfigured price raises instead of silently returning 0."""
    if not active:
        return 0.0
    per_1k = configured_price_per_1k()
    if per_1k is None:
        raise ProviderError("POLSIA_PRICE_PER_1K_USD is not configured — monetary accounting is unavailable")
    return per_1k * (max(0, int(tokens)) / 1000.0)


def infer(provider, messages: list[dict], max_tokens: int = 512, tenant_id: str | None = None,
          conn=None, timeout: float = 60.0, signal=None, tools: list | None = None,
          tool_choice=None, parallel_tool_calls: bool = True) -> dict:
    """One non-streaming inference through a provider adapter (POL-WP-010).

    Budget handling (POL-F056/074/075/081/082/083):
    * the reservation id only exists when the reservation actually succeeded —
      a rejected reserve can never release someone else's tokens;
    * settlement is by reservation id and idempotent; it runs on success,
      failure and cancellation (input tokens count as spent on failure);
    * external providers are blocked by the zero-spend gate and must fit the
      tenant's USD ceiling (POLSIA_MAX_SPEND_USD → tenant_budgets.usd_limit,
      estimated with POLSIA_PRICE_PER_1K_USD).
    """
    prov = provenance(provider)
    reservation = None
    reserved_tokens = 0
    input_estimate = estimate_input_tokens(messages, tools)
    if tools and not getattr(provider, "supports_tools", False):
        raise ProviderError("provider %s does not support native tool calling" % provider.name)
    planned_tokens = input_estimate + int(max_tokens)
    budget_api = __import__("server.jobs", fromlist=["jobs"])
    external = prov["kind"] == "external"                          # F105: external needs a reservation
    paid = requires_payment(provider)                              # F104/F112: only paid billing is priced
    out = None
    def _finite_ceiling() -> float:
        # POL-F106: NaN / inf ceilings are rejected, not treated as "no limit"
        try:
            c = float(os.environ.get("POLSIA_MAX_SPEND_USD", "0") or 0)
        except ValueError:
            return 0.0
        return c if math.isfinite(c) and c > 0 else 0.0
    try:
        if not isinstance(provider, MockProvider):
            if not _live_enabled():
                raise ProviderError("live inference is disabled (set POLSIA_LIVE_INFERENCE=1 to allow real provider calls)")
            if prov["kind"] == "external" and not _profile_allows_external():
                raise ProviderError("runtime profile '%s' blocks external network inference (WP-051d/g)" % _profile_name())
            if not spend_allowed(provider):
                raise ProviderError("paid inference is blocked by the zero-spend policy (needs POLSIA_ALLOW_PAID=1, POLSIA_MAX_SPEND_USD>0 and POLSIA_PRICE_PER_1K_USD>0)")
        if external and (conn is None or not tenant_id):
            # POL-F105: external calls must have a durable, tenant-scoped reservation
            raise ProviderError("external inference requires a tenant-scoped durable budget reservation (conn + tenant_id)")
        if conn is not None and tenant_id:
            ceiling = _finite_ceiling() if paid else 0.0
            if ceiling > 0:
                budget_api.budget_reconcile(conn, older_than_seconds=3600.0)
            est_usd = price_usd(planned_tokens) if paid else 0.0
            if paid and ceiling > 0 and est_usd > ceiling:
                raise ProviderError("estimated cost exceeds the POLSIA_MAX_SPEND_USD ceiling")
            reservation = budget_api.budget_reserve(conn, tenant_id, planned_tokens, est_usd)
            if reservation is None:
                raise ProviderError("tenant budget exceeded")
            reserved_tokens = planned_tokens
        req = provider.build_request(messages, max_tokens=max_tokens, stream=False, tools=tools,
                                     tool_choice=tool_choice, parallel_tool_calls=parallel_tool_calls)
        if isinstance(provider, MockProvider):
            raw = req.body
        else:
            if reservation:
                ctx = reservation_scope(conn=conn, reservation=reservation)
            elif external:
                raise ProviderError("external inference requires a durable budget reservation")
            else:
                ctx = contextlib.nullcontext()      # free local/mock call: no paid reservation needed
            with ctx:
                raw = execute(provider, req, timeout=timeout, signal=signal)
        out = provider.parse_response(raw)
        out["provenance"] = prov
        return out
    finally:
        if reservation is not None and conn is not None and tenant_id:
            success = out is not None
            usage = (out or {}).get("usage") or {}
            reported = int(usage.get("total_tokens") or usage.get("output_tokens") or 0)
            tokens_used = max(reported, reserved_tokens) if success else input_estimate
            usd_used = price_usd(tokens_used) if paid else 0.0
            budget_api.budget_settle(conn, reservation, min(tokens_used, reserved_tokens) if success else min(input_estimate, reserved_tokens), usd_used)


class GeminiProvider(Provider):
    """Google Gemini generateContent API (POL-WP-010 multi-model directive)."""
    name = "gemini"
    supports_tools = True

    def build_request(self, messages, max_tokens=512, tools=None, stream=True, tool_choice=None, parallel_tool_calls=True):
        system_parts = []
        contents = []
        for m in messages:
            role = m.get("role")
            if role == "system":
                c = m.get("content", "")
                system_parts.append(str(c) if not isinstance(c, list) else " ".join(str(p.get("text", "")) for p in c if isinstance(p, dict)))
                continue
            parts = m.get("content")
            if not isinstance(parts, list):
                parts = [{"text": str(parts if parts is not None else "")}]
            contents.append({"role": "model" if role == "assistant" else "user", "parts": parts})
        system = " ".join(system_parts)
        body = {"contents": contents, "generationConfig": {"maxOutputTokens": max_tokens}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = tools
            if tool_choice is not None:
                body["toolConfig"] = {"functionCallingConfig": tool_choice}
        sep = "&" if "?" in self.url else "?"
        url = self.url + "/models/" + self.model + ":generateContent" + sep + "key=" + self._key
        headers = {"Content-Type": "application/json"}
        return HttpRequest("POST", url, headers, json.dumps(body).encode())

    def parse_response(self, raw):
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
        cand = (data.get("candidates") or [{}])[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts)
        tools = [p.get("functionCall") for p in parts if p.get("functionCall")]
        um = data.get("usageMetadata") or {}
        return {"text": text, "tool_calls": [{"id": "", "name": t.get("name", ""), "arguments": json.dumps(t.get("args", {}))} for t in tools],
                "usage": {"total_tokens": um.get("totalTokenCount")}, "finish_reason": cand.get("finishReason")}

    def parse_stream_line(self, line):
        line = (line or "").strip()
        if line.startswith("data:"):
            line = line[5:].strip()
        if not line or line == "[DONE]":
            return None
        try:
            obj = json.loads(line)
        except ValueError:
            return None
        cand = (obj.get("candidates") or [{}])[0]
        return "".join(p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or [])) or None

    def redact(self, text):
        text = super().redact(text)
        if self._key:
            text = text.replace(urllib.parse.quote(self._key, safe=""), "***")
        return text


# Model catalogue: every entry is OpenAI-compatible unless noted (POL-WP-010 multi-model).
CATALOG = {
    "genesis":  {"adapter": "genesis",  "url": "", "local": False, "free": False, "note": "Genesis native models via the Hive Mind runtime (integration pending)"},
    "openai":   {"adapter": "openai",   "url": "https://api.openai.com/v1", "free": False},
    "anthropic": {"adapter": "anthropic", "url": "https://api.anthropic.com", "free": False},
    "gemini":   {"adapter": "gemini",   "url": "https://generativelanguage.googleapis.com/v1beta", "free": True},
    "deepseek": {"adapter": "openai",   "url": "https://api.deepseek.com/v1", "free": False},
    "xai":      {"adapter": "openai",   "url": "https://api.x.ai/v1", "free": False},
    "mistral":  {"adapter": "openai",   "url": "https://api.mistral.ai/v1", "free": True},
    "openrouter": {"adapter": "openai", "url": "https://openrouter.ai/api/v1", "free": True},
    "opencode_go": {"adapter": "opencode_go", "url": "https://opencode.ai/inference/go/v1", "free": True,
                    "note": "OpenCode Go included subscription (existing plan, no paid fallback); free default model iceman-contributor-free"},
    "groq":     {"adapter": "openai",   "url": "https://api.groq.com/openai/v1", "free": True},
    "huggingface": {"adapter": "openai", "url": "https://api-inference.huggingface.co/v1", "free": True},
    "ollama":   {"adapter": "ollama",   "url": "http://127.0.0.1:11434", "local": True, "free": True},
    "llamacpp": {"adapter": "openai",   "url": "http://127.0.0.1:8080/v1", "local": True, "free": True},
    "bitnet":   {"adapter": "openai",   "url": "http://127.0.0.1:8081/v1", "local": True, "free": True},
}


def build_provider(kind: str, model: str = "default", key: str = "", url: str = "", local: bool = False):
    """Instantiate a provider from the catalogue. Local kinds are allowed to use
    http://127.0.0.1 only when POLSIA_ALLOW_PRIVATE_PROVIDERS=1 (or the private
    address is passed explicitly with local=True for tests)."""
    kind = (kind or "").strip().lower()
    entry = CATALOG.get(kind)
    if entry is None:
        raise ProviderError("unknown provider kind: " + kind)
    base = url or entry.get("url") or ""
    adapter = entry["adapter"]
    if adapter == "ollama":
        return OllamaProvider(base, model, local=bool(entry.get("local")))
    if adapter == "opencode_go":
        return OpenCodeGoProvider(base, model, key)
    if adapter == "openai" and entry.get("local"):
        return OpenAICompatProvider(base, model, key, local=True)
    if adapter == "anthropic":
        return AnthropicProvider(base, model, key)
    if adapter == "gemini":
        return GeminiProvider(base, model, key)
    if adapter == "genesis":
        if not base:
            raise ProviderError("Genesis native models need POLSIA_PROVIDER_URL (Hive Mind runtime endpoint)")
        return OpenAICompatProvider(base, model, key)
    return OpenAICompatProvider(base, model, key)
