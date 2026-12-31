"""Shared URL, host, and export sanitization helpers."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlsplit

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")
_IP_BLOCKED_NAMES = {"localhost", "localhost.localdomain", "metadata.google.internal"}


def csv_safe(value: object) -> str:
    """Neutralize spreadsheet formula injection including fullwidth prefixes."""
    text = "" if value is None else str(value)
    stripped = text.lstrip(" ")
    if text.startswith(_FORMULA_PREFIXES) or stripped.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def _is_forbidden_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_public_host(host: str, *, allow_private: bool = False) -> str:
    """Reject empty, malformed, loopback, link-local, or private hosts."""
    cleaned = (host or "").strip().rstrip(".").lower()
    if not cleaned or any(ch in cleaned for ch in ("/", "\\", "@", " ", "\r", "\n", "\t")):
        raise ValueError("میزبان نامعتبر است")
    if not allow_private:
        if cleaned in _IP_BLOCKED_NAMES or cleaned.endswith((".local", ".internal", ".localhost")):
            raise ValueError("اتصال به نشانی داخلی مجاز نیست")
        try:
            literal = ipaddress.ip_address(cleaned)
        except ValueError:
            literal = None
        if literal is not None and _is_forbidden_ip(literal):
            raise ValueError("اتصال به نشانی داخلی یا خصوصی مجاز نیست")
        if literal is None:
            try:
                infos = socket.getaddrinfo(cleaned, None, type=socket.SOCK_STREAM)
            except OSError:
                infos = []
            for info in infos:
                try:
                    resolved = ipaddress.ip_address(info[4][0])
                except (IndexError, ValueError):
                    continue
                if _is_forbidden_ip(resolved):
                    raise ValueError("میزبان به نشانی داخلی یا خصوصی ارجاع می‌دهد")
    return cleaned


def validate_external_base_url(
    url: str,
    *,
    require_https: bool = False,
    allow_private: bool = False,
    allowed_hosts: set[str] | None = None,
) -> str:
    """Validate an external provider API base URL against SSRF and credential leaks."""
    raw = (url or "").strip().rstrip("/")
    parsed = urlsplit(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ({"https"} if require_https else {"https", "http"}):
        raise ValueError("نشانی سرویس باید با https:// آغاز شود" if require_https else "پروتکل نشانی نامعتبر است")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("نشانی سرویس نباید شامل نام کاربری یا رمز عبور باشد")
    if parsed.query or parsed.fragment:
        raise ValueError("نشانی پایه سرویس نباید شامل query یا fragment باشد")
    normalized_host = parsed.hostname.strip().rstrip(".").lower()
    if allowed_hosts is not None:
        if normalized_host not in {h.lower() for h in allowed_hosts}:
            raise ValueError("میزبان سرویس در فهرست مجاز نیست")
        # Exact allowlisted official provider hostnames skip DNS fake-IP false positives.
        return raw
    validate_public_host(normalized_host, allow_private=allow_private)
    return raw


def validate_safe_media_url(url: str | None) -> str | None:
    """Allow only root-relative local paths or clean HTTPS URLs for media/cover fields."""
    if url is None:
        return None
    raw = url.strip()
    if not raw:
        return None
    if re.search(r"[\x00-\x1f\x7f\\]", raw):
        raise ValueError("نشانی تصویر نامعتبر است")
    if raw.startswith("/") and not raw.startswith("//"):
        return raw
    parsed = urlsplit(raw)
    if parsed.scheme.lower() == "https" and parsed.hostname and parsed.username is None and parsed.password is None:
        return raw
    raise ValueError("نشانی تصویر باید مسیر نسبی یا HTTPS باشد")
