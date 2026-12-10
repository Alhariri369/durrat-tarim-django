import json
import logging
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.message import sanitize_address

logger = logging.getLogger(__name__)


def _format_resend_address(addr: str, encoding: str) -> str:
    """Format an email address for Resend's JSON API.

    Preserves clean UTF-8 display names (e.g. Arabic store names) instead of
    RFC-2047 encoding them, while delegating ASCII addresses to Django's
    `sanitize_address` for identical validation and formatting.
    """
    display_name, email_addr = parseaddr(addr)
    if display_name and not display_name.isascii() and email_addr:
        clean_name = display_name.replace("\r", "").replace("\n", "").strip()
        clean_email = sanitize_address(email_addr, encoding)
        return f"{clean_name} <{clean_email}>"
    return sanitize_address(addr, encoding)


class ResendEmailBackend(BaseEmailBackend):
    """Django email backend that sends via the Resend HTTP API."""

    API_URL = "https://api.resend.com/emails"

    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = settings.RESEND_API_KEY
        self.timeout = settings.RESEND_TIMEOUT

    def send_messages(self, email_messages):
        if not email_messages:
            return 0
        if not self.api_key:
            if not self.fail_silently:
                raise ValueError("RESEND_API_KEY is not configured")
            return 0

        sent = 0
        for message in email_messages:
            try:
                self._send(message)
                sent += 1
            except Exception:
                if not self.fail_silently:
                    raise
        return sent

    def _sanitize_error_body(self, body: str) -> str:
        snippet = (body or "")[:500]
        if self.api_key:
            snippet = snippet.replace(self.api_key, "[REDACTED]")
        return snippet

    def _send(self, message):
        payload = {
            "from": _format_resend_address(message.from_email, message.encoding),
            "to": [
                _format_resend_address(addr, message.encoding)
                for addr in message.recipients()
            ],
            "subject": message.subject,
        }

        if message.content_subtype == "html":
            payload["html"] = message.body
        else:
            payload["text"] = message.body

        if hasattr(message, "alternatives"):
            for alt_content, alt_type in message.alternatives:
                if alt_type == "text/html":
                    payload["html"] = alt_content
                    break

        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.API_URL,
            data=data,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "durrat-tarim-django/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp.read()
        except urllib.error.HTTPError as exc:
            body = self._sanitize_error_body(exc.read().decode(errors="replace"))
            logger.error("Resend HTTP %s: %s", exc.code, body)
            raise RuntimeError(f"Resend HTTP {exc.code}: {body}") from exc
        except OSError as exc:
            logger.error("Resend network error: %s", exc)
            raise RuntimeError(f"Resend network error: {exc}") from exc
