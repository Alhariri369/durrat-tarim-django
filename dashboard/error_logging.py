"""Fail-safe 5xx error logging with secret scrubbing and correlation UUIDs."""

from __future__ import annotations

import logging
import re
import sys
import traceback
import uuid

logger = logging.getLogger(__name__)

SENSITIVE_KEY_SUBSTRINGS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "key",
    "auth",
    "cookie",
    "session",
    "csrf",
    "credit",
    "card",
    "cvv",
    "ssn",
)

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_KV_SECRET_RE = re.compile(
    r"((?:password|passwd|secret|token|api_key|apikey)\s*[=:]\s*)([^\s&,'\";]+)",
    re.IGNORECASE,
)

MAX_QUERY_KEYS = 50
MAX_QUERY_VAL_LEN = 300
MAX_TRACEBACK_LEN = 20000


def scrub_query_params(query_dict) -> dict[str, str]:
    """Return a JSON-safe dict of query parameters with sensitive values redacted."""
    if not query_dict:
        return {}
    cleaned: dict[str, str] = {}
    for index, key in enumerate(query_dict.keys()):
        if index >= MAX_QUERY_KEYS:
            break
        key_str = str(key)[:100]
        lower_key = key_str.lower()
        if any(sub in lower_key for sub in SENSITIVE_KEY_SUBSTRINGS):
            cleaned[key_str] = "[REDACTED]"
            continue
        values = query_dict.getlist(key) if hasattr(query_dict, "getlist") else [query_dict.get(key, "")]
        raw_value = ",".join(str(v) for v in values)
        cleaned[key_str] = scrub_text(raw_value, max_len=MAX_QUERY_VAL_LEN)
    return cleaned


def scrub_text(text: str, max_len: int = 2000) -> str:
    """Redact common bearer/key=value secrets and cap length."""
    if not text:
        return ""
    sanitized = _BEARER_RE.sub(r"\1[REDACTED]", str(text))
    sanitized = _KV_SECRET_RE.sub(r"\1[REDACTED]", sanitized)
    if len(sanitized) > max_len:
        return sanitized[: max_len - 3] + "..."
    return sanitized


def extract_client_ip(request) -> str:
    """Extract client IP honoring the first X-Forwarded-For entry."""
    meta = getattr(request, "META", {}) or {}
    forwarded_for = meta.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded_for:
        return forwarded_for.split(",", 1)[0].strip()[:64]
    return str(meta.get("REMOTE_ADDR", "") or "")[:64]


def record_server_error(
    request,
    exc: BaseException | None = None,
    *,
    status_code: int = 500,
) -> uuid.UUID:
    """Log a 5xx error to stdout and best-effort persist it to ErrorLog.

    Always returns the correlation UUID (reusing an existing ID if this
    request was already logged) and never raises.
    """
    existing_id = getattr(request, "_error_log_id", None)
    if isinstance(existing_id, uuid.UUID):
        return existing_id

    error_id = uuid.uuid4()
    request._error_log_id = error_id

    if exc is not None:
        exception_type = f"{type(exc).__module__}.{type(exc).__qualname__}"
        raw_message = str(exc)
        raw_tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    else:
        exc_type, exc_val, exc_tb = sys.exc_info()
        if exc_type is not None:
            exception_type = f"{exc_type.__module__}.{exc_type.__qualname__}"
            raw_message = str(exc_val or "")
            raw_tb = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        else:
            exception_type = "ServerError"
            raw_message = f"HTTP {status_code} response without active exception"
            raw_tb = ""

    exception_type = exception_type[:200]
    message = scrub_text(raw_message, max_len=2000)
    tb_text = scrub_text(raw_tb, max_len=MAX_TRACEBACK_LEN)
    method = str(getattr(request, "method", "") or "")[:16]
    path = str(getattr(request, "path", "") or "")[:500]
    query_params = scrub_query_params(getattr(request, "GET", None))
    ip_address = extract_client_ip(request)
    user_agent = str((getattr(request, "META", {}) or {}).get("HTTP_USER_AGENT", "") or "")[:300]

    user = None
    user_email = ""
    try:
        req_user = getattr(request, "user", None)
        if req_user is not None and getattr(req_user, "is_authenticated", False):
            user = req_user
            user_email = str(getattr(req_user, "email", "") or "")[:320]
    except Exception:
        user = None
        user_email = ""

    # Log to stdout FIRST so correlation ID survives even if PostgreSQL is down.
    logger.error(
        "5xx error_id=%s status=%s type=%s method=%s path=%s user=%s message=%s",
        error_id,
        status_code,
        exception_type,
        method,
        path,
        user_email or "anon",
        message,
    )

    try:
        from .models import ErrorLog

        ErrorLog.objects.create(
            id=error_id,
            status_code=status_code,
            exception_type=exception_type,
            message=message,
            traceback=tb_text,
            method=method,
            path=path,
            query_params=query_params,
            user=user,
            user_email_snapshot=user_email,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    except Exception:
        logger.warning(
            "Failed to persist ErrorLog %s to database", error_id, exc_info=True
        )

    return error_id
