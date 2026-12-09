"""Safe webpage fetching, SSRF protection, and clean HTML text/fact extraction."""

from __future__ import annotations

from html.parser import HTMLParser
import ipaddress
import re
import socket
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from app.core.exceptions import JarvisError

BLOCKED_TAGS = {"script", "style", "noscript", "svg", "iframe", "template"}


class _ReadableHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.meta_description: Optional[str] = None
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        lower = tag.lower()
        if lower in BLOCKED_TAGS:
            self._skip_depth += 1
            return
        if lower == "title":
            self._in_title = True
        elif lower == "meta":
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            if attr_map.get("name", "").lower() == "description" and attr_map.get("content"):
                self.meta_description = attr_map["content"].strip()[:500]
        elif lower in {"p", "h1", "h2", "h3", "h4", "li", "article", "section", "br", "tr"}:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in BLOCKED_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if lower == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = re.sub(r"\s+", " ", data).strip()
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        else:
            self._chunks.append(cleaned + " ")

    def extracted_text(self) -> str:
        raw = "".join(self._chunks)
        lines = [re.sub(r"\s+", " ", line).strip() for line in raw.splitlines()]
        non_empty = [line for line in lines if len(line) >= 2]
        return "\n".join(non_empty)


def validate_public_http_url(url: str, *, allow_unverified_dns: bool = False) -> str:
    """Validate URL scheme and block localhost/private-network SSRF targets."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise JarvisError(
            "Only valid public http:// or https:// URLs can be summarized.",
            status_code=400,
            error_code="WEB_INVALID_URL",
        )

    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "0.0.0.0"} or host.endswith((".local", ".internal", ".localhost")):
        raise JarvisError(
            f"Refusing to fetch private or local host '{host}'.",
            status_code=403,
            error_code="WEB_SSRF_BLOCKED",
        )

    try:
        ip_obj = ipaddress.ip_address(host)
        if _is_disallowed_ip(ip_obj):
            raise JarvisError(
                "Refusing to fetch private, loopback, or link-local IP address.",
                status_code=403,
                error_code="WEB_SSRF_BLOCKED",
            )
    except ValueError:
        if not allow_unverified_dns:
            try:
                infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
                for _fam, _type, _proto, _canon, sockaddr in infos:
                    resolved_ip = ipaddress.ip_address(sockaddr[0])
                    if _is_disallowed_ip(resolved_ip):
                        raise JarvisError(
                            f"Host '{host}' resolved to a restricted private IP.",
                            status_code=403,
                            error_code="WEB_SSRF_BLOCKED",
                        )
            except JarvisError:
                raise
            except socket.gaierror as exc:
                raise JarvisError(
                    f"Unable to resolve hostname '{host}': {exc}",
                    status_code=502,
                    error_code="WEB_DNS_FAILED",
                ) from exc

    return cleaned


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def extract_facts_from_text(text: str, *, max_facts: int = 8) -> list[str]:
    """Extract concise factual statements directly from retrieved webpage text."""
    candidates: list[str] = []
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            s = sentence.strip()
            if 28 <= len(s) <= 280 and s not in candidates:
                candidates.append(s)
            if len(candidates) >= max_facts:
                return candidates
    return candidates


async def fetch_and_extract_webpage(
    url: str,
    *,
    timeout_seconds: float = 12.0,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> dict[str, Any]:
    """Fetch a public webpage safely and extract readable text + direct factual sentences."""
    safe_url = validate_public_http_url(url, allow_unverified_dns=(transport is not None))
    kwargs: dict[str, Any] = {
        "timeout": timeout_seconds,
        "follow_redirects": True,
        "headers": {"User-Agent": "JARVIS-WebIntelligence/1.0 (+https://localhost)"},
    }
    if transport is not None:
        kwargs["transport"] = transport

    try:
        async with httpx.AsyncClient(**kwargs) as client:
            resp = await client.get(safe_url)
    except httpx.HTTPError as exc:
        raise JarvisError(
            f"Failed to fetch webpage '{safe_url}': {exc}",
            status_code=502,
            error_code="WEB_FETCH_FAILED",
        ) from exc

    if resp.status_code >= 400:
        raise JarvisError(
            f"Webpage returned HTTP {resp.status_code} for '{safe_url}'.",
            status_code=502,
            error_code="WEB_FETCH_HTTP_ERROR",
        )

    content_type = (resp.headers.get("content-type") or "").lower()
    raw_text = resp.text[:400_000]
    if "html" in content_type or "<html" in raw_text[:400].lower():
        parser = _ReadableHtmlParser()
        parser.feed(raw_text)
        title = " ".join(parser.title_parts).strip() or safe_url
        extracted = parser.extracted_text()[:16000]
        description = parser.meta_description
    else:
        title = safe_url
        extracted = raw_text[:16000].strip()
        description = None

    facts = extract_facts_from_text(extracted, max_facts=8)
    domain = (urlparse(safe_url).hostname or "").lower()
    return {
        "url": str(resp.url) if getattr(resp, "url", None) else safe_url,
        "domain": domain,
        "title": title[:200],
        "description": description,
        "content_excerpt": extracted[:5000],
        "extracted_facts": facts,
        "character_count": len(extracted),
    }
