"""Online LLM clients and local, content-addressed call receipts.

An injected transport follows urllib's open(request, timeout=...) interface.
It returns a binary response context manager and must never follow redirects.
"""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import ssl
import time
from typing import Any, Callable, Literal
import urllib.error
import urllib.parse
import urllib.request

from .repair import LLMClient


_OPENAI_URL = "https://api.openai.com/v1"
_ANTHROPIC_URL = "https://api.anthropic.com"
_ANTHROPIC_MODEL = "claude-sonnet-4-20250514"
_MAX_BYTES = 8 * 1024 * 1024
_RETRY_CODES = {429, 500, 502, 503, 504}
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def _validate_base_url(url: str) -> str:
    if not url or any(c.isspace() or ord(c) < 32 or c in "\\?#" for c in url):
        raise ValueError("invalid LLM base URL")
    parts = urllib.parse.urlsplit(url)
    if not parts.hostname or parts.username is not None or "%" in parts.netloc:
        raise ValueError("expected a host without credentials in the LLM base URL")
    if parts.scheme != "https":
        if parts.scheme != "http" or parts.hostname not in _LOOPBACK:
            raise ValueError("LLM base URL requires HTTPS except on loopback")
    # urlsplit and urllib.request must agree on the complete authority, including IPv6.
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    authority = host if parts.port is None else f"{host}:{parts.port}"
    if parts.netloc.lower() != authority:
        raise ValueError("invalid LLM base URL authority")
    return url.rstrip("/")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "LLM redirect refused", headers, fp)


def _json_bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _text_blocks(blocks, kind: str) -> str:
    if not isinstance(blocks, list):
        raise ValueError("expected LLM content blocks")
    texts = [b.get("text") for b in blocks if isinstance(b, dict) and b.get("type") == kind]
    if not texts or not all(isinstance(t, str) for t in texts):
        raise ValueError("missing or invalid LLM text")
    return "".join(texts)


class _JSONClient:
    def __init__(self, api_key, model, base_url, temperature, timeout_sec, max_retries,
                 max_response_bytes, retry_base_sec, transport):
        if not api_key or not api_key.strip() or "\n" in api_key or "\r" in api_key:
            raise ValueError("invalid API key")
        if not model or not model.strip():
            raise ValueError("missing model")
        if type(max_response_bytes) is not int or not 0 < max_response_bytes <= _MAX_BYTES:
            raise ValueError("max_response_bytes must be between 1 and 8 MiB")
        if type(max_retries) is not int or max_retries < 0 or retry_base_sec < 0 or timeout_sec <= 0:
            raise ValueError("invalid retry or timeout settings")
        self._api_key = api_key
        self.model = model
        self.base_url = _validate_base_url(base_url)
        self.temperature = temperature
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries
        self.max_response_bytes = max_response_bytes
        self.retry_base_sec = retry_base_sec
        if transport is None:
            handlers = [_NoRedirectHandler(), urllib.request.HTTPSHandler(context=ssl.create_default_context())]
            if urllib.parse.urlsplit(self.base_url).hostname in _LOOPBACK:
                handlers.append(urllib.request.ProxyHandler({}))
            transport = urllib.request.build_opener(*handlers).open
        self._transport = transport

    def cache_identity(self) -> dict:
        return dict(provider=self.provider, base_url=self.base_url, api_style=self.api_style,
                    model=self.model, temperature=self.temperature)

    def _post(self, endpoint, headers, payload):
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        body = _json_bytes(dict(payload, model=self.model))
        for attempt in range(self.max_retries + 1):
            request = urllib.request.Request(self.base_url + endpoint, data=body, method="POST",
                                             headers={"Content-Type": "application/json", **headers})
            try:
                with self._transport(request, timeout=self.timeout_sec) as response:
                    status = getattr(response, "status", 200)
                    if not 200 <= status < 300:
                        raise urllib.error.HTTPError(request.full_url, status, "LLM request failed", {}, None)
                    raw = response.read(self.max_response_bytes + 1)
                break
            except urllib.error.HTTPError as exc:
                exc.close()
                if exc.code not in _RETRY_CODES or attempt == self.max_retries:
                    raise
            except (TimeoutError, urllib.error.URLError):
                if attempt == self.max_retries:
                    raise
            time.sleep(self.retry_base_sec * 2**attempt)
        if len(raw) > self.max_response_bytes:
            raise ValueError("LLM response exceeds max_response_bytes")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("expected an LLM response object")
        return result


class OpenAICompatibleClient(_JSONClient):
    provider = "openai"

    def __init__(self, api_key: str, model: str, *, base_url: str = _OPENAI_URL,
                 api_style: Literal["chat", "responses"] = "chat", temperature: float | None = None,
                 timeout_sec: float = 120.0, max_retries: int = 2, max_response_bytes: int = _MAX_BYTES,
                 retry_base_sec: float = 1.5, transport: Callable | None = None):
        if api_style not in ("chat", "responses"):
            raise ValueError("api_style must be chat or responses")
        self.api_style = api_style
        super().__init__(api_key, model, base_url, temperature, timeout_sec, max_retries,
                         max_response_bytes, retry_base_sec, transport)

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        headers = {"Authorization": f"Bearer {self._api_key}"}
        if self.api_style == "chat":
            messages = [{"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}]
            data = self._post("/chat/completions", headers, {"messages": messages})
            try:
                content = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:
                raise ValueError("missing chat response content") from exc
            return content if isinstance(content, str) else _text_blocks(content, "text")
        data = self._post("/responses", headers, {"instructions": system_prompt, "input": user_prompt})
        if isinstance(data.get("output_text"), str):
            return data["output_text"]
        output = data.get("output")
        if not isinstance(output, list):
            raise ValueError("missing Responses API output")
        blocks = []
        for item in output:
            if isinstance(item, dict) and item.get("type", "message") == "message":
                if not isinstance(item.get("content"), list):
                    raise ValueError("invalid Responses API message")
                blocks.extend(item["content"])
        return _text_blocks(blocks, "output_text")


class AnthropicClient(_JSONClient):
    provider = "anthropic"
    api_style = "messages"

    def __init__(self, api_key: str, model: str = _ANTHROPIC_MODEL, *, base_url: str = _ANTHROPIC_URL,
                 max_tokens: int = 8192, temperature: float | None = None,
                 anthropic_version: str = "2023-06-01", timeout_sec: float = 120.0,
                 max_retries: int = 2, max_response_bytes: int = _MAX_BYTES,
                 retry_base_sec: float = 1.5, transport: Callable | None = None):
        self.max_tokens = max_tokens
        self.anthropic_version = anthropic_version
        super().__init__(api_key, model, base_url, temperature, timeout_sec, max_retries,
                         max_response_bytes, retry_base_sec, transport)

    def cache_identity(self) -> dict:
        return dict(super().cache_identity(), max_tokens=self.max_tokens, anthropic_version=self.anthropic_version)

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        headers = {"x-api-key": self._api_key, "anthropic-version": self.anthropic_version}
        payload = {"system": system_prompt, "max_tokens": self.max_tokens,
                   "messages": [{"role": "user", "content": user_prompt}]}
        data = self._post("/v1/messages", headers, payload)
        return _text_blocks(data.get("content"), "text")


_RECEIPT_SCHEMA = "formalchemgen.llm_call@1"


def _write_receipt(path: Path, receipt: dict):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(16)}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(_json_bytes(receipt))
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class CachedLLMClient:
    def __init__(self, inner: LLMClient, calls_dir: Path | str, *, stage: str = "call",
                 prompt_version: str = "v1"):
        self.inner = inner
        self.calls_dir = Path(calls_dir)
        self.stage = stage
        self.prompt_version = prompt_version

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        identify = getattr(self.inner, "cache_identity", None)
        identity = identify() if callable(identify) else type(self.inner).__name__
        prompts = {"system_prompt": system_prompt, "user_prompt": user_prompt}
        inputs = dict(prompts, identity=identity, prompt_version=self.prompt_version)
        key = sha256(_json_bytes(inputs)).hexdigest()
        path = self.calls_dir / f"{key[:24]}.json"
        try:
            cached = json.loads(path.read_bytes())
        except FileNotFoundError:
            pass
        else:
            if (isinstance(cached, dict) and cached.get("schema") == _RECEIPT_SCHEMA
                    and cached.get("cache_key") == key and isinstance(cached.get("response_text"), str)):
                return cached["response_text"]
            raise ValueError("invalid LLM call receipt")

        response = self.inner.complete(system_prompt, user_prompt)
        meta = identity if isinstance(identity, dict) else {}
        receipt = dict(schema=_RECEIPT_SCHEMA, cache_key=key, stage=self.stage,
                       prompt_version=self.prompt_version, provider=meta.get("provider", type(self.inner).__name__),
                       base_url_host=urllib.parse.urlsplit(meta.get("base_url") or "").hostname,
                       model=meta.get("model"), prompt_sha256=sha256(_json_bytes(prompts)).hexdigest(),
                       response_text=response)
        # A proxy may echo authentication headers in an otherwise successful response.
        if isinstance(self.inner, _JSONClient):
            key_echoed = self.inner._api_key in response or self.inner._api_key in receipt.values()
            if key_echoed:
                return response
        if "authorization" in response.lower() or "x-api-key" in response.lower():
            return response
        _write_receipt(path, receipt)
        return response


def _settings(provider=None, model=None, base_url=None, api_style=None):
    names = set(os.environ)
    default = "anthropic" if "ANTHROPIC_API_KEY" in names and "OPENAI_API_KEY" not in names else "openai"
    provider = (provider or os.getenv("FORMALCHEMGEN_LLM_PROVIDER") or default).lower()
    model = model or os.getenv("FORMALCHEMGEN_LLM_MODEL")
    if provider == "openai":
        return (provider, model or "gpt-4o-mini", base_url or os.getenv("OPENAI_BASE_URL") or _OPENAI_URL,
                api_style or os.getenv("FORMALCHEMGEN_API_STYLE") or "chat")
    if provider == "anthropic":
        return (provider, model or _ANTHROPIC_MODEL,
                base_url or os.getenv("ANTHROPIC_BASE_URL") or _ANTHROPIC_URL, "messages")
    raise ValueError("FORMALCHEMGEN_LLM_PROVIDER must be openai or anthropic")


def create_llm_client_from_env(*, provider=None, model=None, base_url=None, api_style=None,
                               temperature=None, calls_dir=None, stage="call", prompt_version="v1") -> LLMClient:
    provider, model, url, style = _settings(provider, model, base_url, api_style)
    variable = "OPENAI_API_KEY" if provider == "openai" else "ANTHROPIC_API_KEY"
    key = os.getenv(variable)
    if not key or not key.strip():
        raise RuntimeError(f"Missing {variable} for provider {provider}")
    client: LLMClient
    if provider == "openai":
        client = OpenAICompatibleClient(key, model, base_url=url, api_style=style, temperature=temperature)
    else:
        client = AnthropicClient(key, model, base_url=url, temperature=temperature)
    if calls_dir is not None:
        return CachedLLMClient(client, calls_dir, stage=stage, prompt_version=prompt_version)
    return client


def llm_env_status() -> dict[str, Any]:
    """Report credential variable presence without retrieving either secret."""
    provider, model, url, style = _settings()
    names = set(os.environ)
    openai = "OPENAI_API_KEY" in names
    anthropic = "ANTHROPIC_API_KEY" in names
    return dict(configured=openai if provider == "openai" else anthropic, provider=provider,
                openai_key_set=openai, anthropic_key_set=anthropic,
                base_url_host=urllib.parse.urlsplit(_validate_base_url(url)).hostname,
                model=model, api_style=style)
