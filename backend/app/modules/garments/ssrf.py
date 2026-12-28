"""SSRF-hardened HTTPS URL import & e-commerce platform recognition (SECURITY_AND_PRIVACY §4.3).

Mandatory security invariants (ADR-005 & SECURITY_AND_PRIVACY.md §4.3):
- Only `https://` URLs with public DNS hostnames and default port 443 are accepted.
- Rejects userinfo (`user:pass@`), raw IP literals (`127.0.0.1`, `[::1]`, etc.),
  `.local`, `.internal`, `.localhost`, `localhost`, non-443 ports.
- Resolves DNS explicitly and rejects loopback, RFC 1918, CG-NAT (`100.64.0.0/10`),
  link-local / cloud IMDS (`169.254.0.0/16`), IPv6 ULA (`fc00::/7`), unspecified,
  multicast, and non-global addresses.
- Connects directly to the validated public IP (`Host` header + TLS SNI verification)
  with HTTP auto-redirects disabled, re-validating DNS + IP at EVERY redirect hop (<= 3).
- Enforces strict connect/read timeouts and <= 1 MB response streaming cap.
- Never scrapes product images; falls back seamlessly to `manual_upload_required`.
"""

from __future__ import annotations

import asyncio
import html
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.config import Settings

_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_IPV6_ULA_NET = ipaddress.ip_network("fc00::/7")
_ALLOWED_CONTENT_TYPES = frozenset({"text/html", "application/xhtml+xml", "application/json"})

_OG_TITLE_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:title|twitter:title)["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_HTML_TITLE_RE = re.compile(r"<title[^>]*>([^<]{1,200})</title>", re.IGNORECASE)


class DisallowedUrlError(Exception):
    """Raised when URL syntax, DNS target, or redirect hop fails SSRF validation."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "INVALID_OR_DISALLOWED_URL"
        self.message = message


DnsResolver = Callable[[str], Awaitable[list[str]]]


class SafeHttpClientFactory(Protocol):
    """Factory returning an AsyncClient configured without auto-redirects."""

    def __call__(
        self, *, hostname: str, pinned_ip: str, timeout: httpx.Timeout
    ) -> httpx.AsyncClient: ...


@dataclass(frozen=True, slots=True)
class UrlImportMetadataResult:
    """Result returned by SSRF-safe URL import (never bypasses platform protections)."""

    detected_source: str
    extraction_outcome: str
    prefilled_metadata: dict[str, str | None] = field(default_factory=dict)
    message: str = (
        "Automated image retrieval is disabled or unavailable for this retailer. "
        "Please upload a clean product image or screenshot to continue."
    )


def detect_retailer_platform(hostname: str) -> str:
    """Recognize Amazon, Flipkart, Myntra, or generic shopping hostnames."""
    host = hostname.strip().lower().rstrip(".")
    if host.endswith(("amazon.in", "amazon.com", "amzn.in", "amzn.to")):
        return "Amazon"
    if host.endswith(("flipkart.com", "fkrt.it")):
        return "Flipkart"
    if host.endswith(("myntra.com", "myntra.in")):
        return "Myntra"
    return "Other"


def validate_public_ip(ip_str: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Verify IP is globally routable public unicast; reject internal/CG-NAT/IMDS/loopback."""
    try:
        parsed = ipaddress.ip_address(ip_str.strip())
    except ValueError as exc:
        raise DisallowedUrlError("Invalid resolved IP address.") from exc

    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped

    if (
        parsed.is_private
        or parsed.is_loopback
        or parsed.is_link_local
        or parsed.is_multicast
        or parsed.is_reserved
        or parsed.is_unspecified
        or not parsed.is_global
    ):
        raise DisallowedUrlError("URL resolves to a disallowed private, local, or reserved IP.")

    if isinstance(parsed, ipaddress.IPv4Address) and parsed in _CGNAT_NET:
        raise DisallowedUrlError("URL resolves to a disallowed carrier-grade NAT address.")
    if isinstance(parsed, ipaddress.IPv6Address) and parsed in _IPV6_ULA_NET:
        raise DisallowedUrlError("URL resolves to a disallowed IPv6 unique-local address.")

    return parsed


def validate_url_syntax(raw_url: str) -> tuple[str, str]:
    """Validate strict HTTPS-only public hostname syntax without userinfo, ports, or raw IPs."""
    stripped = raw_url.strip()
    if len(stripped) > 2048:
        raise DisallowedUrlError("URL exceeds maximum supported length.")

    parts = urlsplit(stripped)
    if parts.scheme.lower() != "https":
        raise DisallowedUrlError("Only https:// product URLs are permitted.")
    if parts.username is not None or parts.password is not None:
        raise DisallowedUrlError("Credentials in product URLs are disallowed.")
    try:
        port = parts.port
    except ValueError as exc:
        raise DisallowedUrlError("Invalid port in URL.") from exc
    if port not in (None, 443):
        raise DisallowedUrlError("Custom ports are disallowed in product URLs.")

    hostname = (parts.hostname or "").strip().lower().rstrip(".")
    if not hostname or "." not in hostname:
        raise DisallowedUrlError("A valid public domain hostname is required.")
    if hostname == "localhost" or hostname.endswith((".local", ".internal", ".localhost")):
        raise DisallowedUrlError("Internal hostnames are disallowed.")

    # Explicitly reject raw IPv4 or IPv6 literals
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise DisallowedUrlError("Raw IP literals are disallowed in product URLs.")

    return hostname, stripped


async def default_dns_resolver(hostname: str) -> list[str]:
    """Resolve A/AAAA public addresses via OS resolver inside executor."""
    loop = asyncio.get_running_loop()
    infos = await loop.run_in_executor(
        None,
        lambda: socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM),
    )
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str):
            ip_val = sockaddr[0].split("%", 1)[0]
            if ip_val not in ips:
                ips.append(ip_val)
    return ips


def _default_pinned_client_factory(
    *, hostname: str, pinned_ip: str, timeout: httpx.Timeout
) -> httpx.AsyncClient:
    """Create httpx AsyncClient pinned directly to validated IP with TLS SNI hostname."""
    return httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
    )


def _format_ip_url(url: str, pinned_ip: str) -> tuple[str, str]:
    """Rewrite URL netloc to validated IP literal while preserving original Host header."""
    parts = urlsplit(url)
    host_header = parts.netloc
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    pinned_url = f"https://{ip_host}{parts.path or '/'}"
    if parts.query:
        pinned_url = f"{pinned_url}?{parts.query}"
    return pinned_url, host_header


def _fallback_name_from_url(raw_url: str, source: str) -> str:
    parts = urlsplit(raw_url)
    segments = [seg for seg in parts.path.split("/") if seg]
    for seg in segments:
        if len(seg) >= 5 and "-" in seg and not seg.startswith(("dp", "p", "buy")):
            cleaned = re.sub(r"[^A-Za-z0-9\s-]", "", seg).replace("-", " ").strip()
            if len(cleaned) >= 4:
                return cleaned.title()[:140]
    return f"{source} Imported Item"


def _extract_safe_html_title(html_bytes: bytes) -> str | None:
    text = html_bytes.decode("utf-8", errors="ignore")
    for pattern in (_OG_TITLE_RE, _HTML_TITLE_RE):
        match = pattern.search(text)
        if match:
            title = html.unescape(match.group(1)).strip()
            if title:
                return title[:140]
    return None


async def inspect_product_url_ssrf_safe(
    *,
    raw_url: str,
    settings: Settings,
    dns_resolver: DnsResolver | None = None,
    client_factory: SafeHttpClientFactory | None = None,
) -> UrlImportMetadataResult:
    """Validate URL + DNS + redirect hops against SSRF and return safe metadata fallback."""
    resolver = dns_resolver or default_dns_resolver
    make_client = client_factory or _default_pinned_client_factory

    current_url = raw_url
    initial_hostname, current_url = validate_url_syntax(current_url)
    detected_source = detect_retailer_platform(initial_hostname)
    timeout = httpx.Timeout(
        connect=settings.url_import_connect_timeout_sec,
        read=settings.url_import_read_timeout_sec,
        write=settings.url_import_read_timeout_sec,
        pool=settings.url_import_connect_timeout_sec,
    )

    extracted_title: str | None = None

    for hop in range(settings.url_import_max_redirects + 1):
        hostname, clean_url = validate_url_syntax(current_url)

        try:
            resolved_ips = await resolver(hostname)
        except OSError:
            resolved_ips = []

        if not resolved_ips:
            # DNS resolution failed or unreachable public host -> fail safely to manual fallback
            break

        # Reject if ANY returned DNS record points to non-public/internal IP space
        validated_ips = [str(validate_public_ip(ip)) for ip in resolved_ips]
        pinned_ip = validated_ips[0]

        pinned_url, host_header = _format_ip_url(clean_url, pinned_ip)
        async with make_client(hostname=hostname, pinned_ip=pinned_ip, timeout=timeout) as client:
            try:
                async with client.stream(
                    "GET",
                    pinned_url,
                    headers={
                        "Host": host_header,
                        "User-Agent": "FitMirror-URL-Prefill/1.0 (+https://fitmirror.app)",
                        "Accept": "text/html,application/xhtml+xml,application/json",
                    },
                    extensions={"sni_hostname": hostname},
                ) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location")
                        if not location:
                            break
                        if hop >= settings.url_import_max_redirects:
                            # Exceeded <= 3 redirect bound -> return manual upload fallback
                            break
                        current_url = urljoin(clean_url, location.strip())
                        # Validate redirect target IMMEDIATELY (catches redirect-to-localhost/IMDS)
                        validate_url_syntax(current_url)
                        continue

                    if resp.status_code >= 400:
                        break

                    content_type = (
                        resp.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    )
                    if content_type and content_type not in _ALLOWED_CONTENT_TYPES:
                        break

                    declared_len = resp.headers.get("content-length")
                    if declared_len is not None:
                        try:
                            if int(declared_len) > settings.url_import_max_bytes:
                                break
                        except ValueError:
                            break

                    buf = bytearray()
                    exceeded = False
                    async for chunk in resp.aiter_bytes():
                        buf.extend(chunk)
                        if len(buf) > settings.url_import_max_bytes:
                            exceeded = True
                            break
                    if not exceeded:
                        extracted_title = _extract_safe_html_title(bytes(buf))
                    break
            except (httpx.HTTPError, OSError):
                break

    fallback_name = extracted_title or _fallback_name_from_url(raw_url, detected_source)
    return UrlImportMetadataResult(
        detected_source=detected_source,
        extraction_outcome="manual_upload_required",
        prefilled_metadata={
            "name": fallback_name,
            "brand": None,
            "source_url": current_url if len(current_url) <= 2048 else raw_url.strip(),
        },
    )
