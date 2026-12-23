"""Translate raw LLM SDK exceptions into concise, actionable error messages."""

from __future__ import annotations

import re
import socket
from collections.abc import Iterator, Sequence

from linkedin_post_studio.config import resolve_llm_provider

_MAX_FALLBACK_LEN = 180
_STATUS_CODE_RE = re.compile(
    r"(?:^\s*|error\s+code\s*[:=]?\s*|status(?:_code|\s+code)?\s*[:=]?\s*|http\s+|['\"]code['\"]\s*:\s*)"
    r"(401|403|404|429|500|502|503|529)\b",
    re.IGNORECASE,
)
_SECRET_RE = re.compile(
    r"(?i:[?&](?:api_?)?key=[^&\s'\"]+)"
    r"|(?i:Bearer\s+\S+)"
    r"|(?i:x-api-key\s*[:=]\s*\S+)"
    r"|\bsk-[A-Za-z0-9_-]{8,}"
    r"|\bAIza[A-Za-z0-9_-]{10,}"
)
_WHITESPACE_RE = re.compile(r"\s+")

_AUTH_MARKERS = (
    "authentication",
    "unauthenticated",
    "unauthorized",
    "invalid api key",
    "invalid_api_key",
    "incorrect api key",
    "api key not valid",
    "invalid x-api-key",
    "api_key_invalid",
    "api_key_expired",
    "api key expired",
)
_RATE_LIMIT_MARKERS = (
    "resource_exhausted",
    "rate limit",
    "rate_limit",
    "ratelimit",
    "quota",
    "too many requests",
)
_ACCESS_MARKERS = (
    "permission denied",
    "permission_denied",
    "billing",
    "credit balance",
)
_NOT_FOUND_MARKERS = (
    "not found",
    "not_found",
    "does not exist",
    "model_not_found",
)
_NETWORK_MARKERS = (
    "connection error",
    "connectionerror",
    "connecterror",
    "failed to resolve",
    "name or service not known",
    "nodename nor servname",
    "getaddrinfo failed",
    "temporary failure in name resolution",
    "network is unreachable",
    "no route to host",
    "connection refused",
    "cannot connect",
    "unable to connect",
)
_TRANSIENT_MARKERS = (
    "overloaded",
    "timeout",
    "timed out",
    "service unavailable",
    "temporarily unavailable",
    "bad gateway",
    "remoteprotocolerror",
    "server disconnected",
    "connection reset",
    "broken pipe",
)


def _iter_exception_chain(exc: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    while stack:
        current = stack.pop()
        obj_id = id(current)
        if obj_id in seen:
            continue
        seen.add(obj_id)
        yield current
        # Push __context__ first so explicit __cause__ is inspected ahead of implicit __context__.
        if current.__context__ is not None:
            stack.append(current.__context__)
        if current.__cause__ is not None:
            stack.append(current.__cause__)


def _strip_brace_blobs(text: str) -> str:
    """Remove raw JSON/dict payloads (including nested braces) from exception text."""
    out: list[str] = []
    depth = 0
    for ch in text:
        if ch == "{":
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
        elif depth == 0:
            out.append(ch)
    return _WHITESPACE_RE.sub(" ", "".join(out)).strip(" \t\r\n-:")


def _redact_secrets(text: str) -> str:
    return _SECRET_RE.sub("[REDACTED]", text)


def _extract_status_code(chain: Sequence[BaseException]) -> int | None:
    # Prefer structured HTTP status attributes (including google.genai APIError.code).
    for err in chain:
        for attr in ("status_code", "code"):
            raw = getattr(err, attr, None)
            if isinstance(raw, int) and not isinstance(raw, bool) and 100 <= raw <= 599:
                return raw
    # Only infer from exception text when no structured status code is attached.
    for err in chain:
        if match := _STATUS_CODE_RE.search(str(err)):
            return int(match.group(1))
    return None


def _matches_error(
    status_code: int | None,
    expected_code: int,
    haystack: str,
    markers: tuple[str, ...],
) -> bool:
    return status_code == expected_code or any(m in haystack for m in markers)


def _format_http_status_error(
    status_code: int | None,
    haystack: str,
    *,
    target: str,
    provider: str,
    clean_model: str,
) -> str | None:
    if _matches_error(status_code, 401, haystack, _AUTH_MARKERS):
        return (
            f"Invalid API key for {target}. Check your API key in your configuration "
            "and make sure it matches the selected provider."
        )
    if _matches_error(status_code, 429, haystack, _RATE_LIMIT_MARKERS):
        return (
            f"Rate limit or quota exceeded for {target}. Wait a moment, try "
            "another model in your configuration, or check your provider plan/billing."
        )
    if _matches_error(status_code, 403, haystack, _ACCESS_MARKERS):
        return (
            f"Access denied for {target}. Check your provider permissions, "
            "billing, or model access."
        )
    if _matches_error(status_code, 404, haystack, _NOT_FOUND_MARKERS):
        subject = f"Model '{clean_model}'" if clean_model else "The selected model"
        return (
            f"{subject} is not available from {provider}. "
            "Choose another model in your configuration."
        )
    return None


def _format_connectivity_error(
    status_code: int | None,
    chain: tuple[BaseException, ...],
    haystack: str,
    *,
    provider: str,
    requires_api_key: bool,
) -> str | None:
    # Only treat connection/DNS errors as network failures when no HTTP status code was received;
    # receiving an HTTP 5xx confirms network reachability and belongs in the provider-outage branch.
    is_network = status_code is None and (
        any(isinstance(err, (ConnectionError, socket.gaierror)) for err in chain)
        or any(marker in haystack for marker in _NETWORK_MARKERS)
    )
    if is_network:
        if not requires_api_key:
            return (
                f"Could not reach {provider}. "
                f"Make sure {provider} is running locally and try again."
            )
        return (
            f"Could not reach {provider}. Check your internet connection and try again."
        )

    is_transient = (
        status_code in (500, 502, 503, 529)
        or any(isinstance(err, TimeoutError) for err in chain)
        or any(marker in haystack for marker in _TRANSIENT_MARKERS)
    )
    if is_transient:
        provider_subject = f"{provider[0].upper()}{provider[1:]}"
        return (
            f"{provider_subject} is temporarily unavailable or timed out. "
            "Please try again in a moment."
        )
    return None


def format_llm_error(
    exc: Exception,
    *,
    model: str = "",
    operation: str = "Draft generation",
) -> str:
    """Translate raw LLM SDK exceptions into concise, actionable messages."""
    clean_model = model.strip()
    spec = resolve_llm_provider(clean_model)
    provider = spec.short_label if spec is not None else "the LLM provider"
    target = f"{provider} ({clean_model})" if clean_model else provider
    chain = tuple(_iter_exception_chain(exc))
    status_code = _extract_status_code(chain)
    haystack = " ".join(f"{type(err).__name__} {err}" for err in chain).lower()

    if message := _format_http_status_error(
        status_code, haystack, target=target, provider=provider, clean_model=clean_model
    ):
        return message

    requires_api_key = spec.requires_api_key if spec is not None else True
    if message := _format_connectivity_error(
        status_code,
        chain,
        haystack,
        provider=provider,
        requires_api_key=requires_api_key,
    ):
        return message

    cleaned = _redact_secrets(_strip_brace_blobs(str(exc)))
    if not cleaned:
        return f"{operation} failed for {target}. Please try again."

    message = f"{operation} failed: {cleaned}"
    if len(message) > _MAX_FALLBACK_LEN:
        message = f"{message[: _MAX_FALLBACK_LEN - 3].rstrip()}..."
    return message
