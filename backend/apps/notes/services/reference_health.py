import ipaddress
import socket
from datetime import timedelta
from urllib.parse import urljoin, urlparse

import requests
from django.db.models import Q
from django.utils import timezone

from apps.notes.models import NoteReference

HEALTH_TIMEOUT = (2.0, 3.0)  # (connect, read) seconds
MAX_REDIRECTS = 3
_USER_AGENT = "Cairn-LinkChecker/1.0"


def _is_public_routable_ip(ip_str: str) -> bool:
    """Return True only for globally routable unicast IPs (blocks SSRF to private/loopback/metadata)."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    return (
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_multicast
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


def validate_outbound_url(url: str) -> bool:
    """Verify URL uses http/https and resolves strictly to globally routable public IPs."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = parsed.hostname
    if not host:
        return False
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)

    # Fast-path IP literals
    try:
        ipaddress.ip_address(host)
        return _is_public_routable_ip(host)
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return False

    if not infos:
        return False

    for info in infos:
        addr = info[4][0]
        if not _is_public_routable_ip(addr):
            return False
    return True


def check_reference_url_health(url: str, *, max_redirects: int = MAX_REDIRECTS) -> tuple[str, int | None]:
    """Check whether an external reference URL responds cleanly (SSRF-safe, manual redirects).

    Returns:
        (health_status, http_status) where health_status in {"ok", "broken", "unchecked"}.
    """
    current_url = (url or "").strip()
    headers = {"User-Agent": _USER_AGENT}

    for _ in range(max_redirects + 1):
        if not validate_outbound_url(current_url):
            return "unchecked", None

        try:
            resp = requests.head(
                current_url,
                timeout=HEALTH_TIMEOUT,
                allow_redirects=False,
                headers=headers,
            )
            if resp.status_code in (405, 501):
                resp.close()
                resp = requests.get(
                    current_url,
                    timeout=HEALTH_TIMEOUT,
                    allow_redirects=False,
                    stream=True,
                    headers={**headers, "Range": "bytes=0-0"},
                )
            status_code = resp.status_code
            location = resp.headers.get("Location")
            resp.close()
        except Exception:
            return "broken", None

        if status_code in (301, 302, 303, 307, 308) and location:
            current_url = urljoin(current_url, location)
            continue

        if 200 <= status_code < 400:
            return "ok", status_code
        # Avoid false-positive "broken" badges on bot-blocking WAFs / rate limits
        if status_code in (403, 429):
            return "unchecked", status_code
        return "broken", status_code

    return "broken", None


def check_stale_references(
    *,
    batch_size: int = 50,
    recheck_after_hours: int = 24,
) -> dict[str, int]:
    """Check unchecked or stale NoteReference rows in batches (deduplicated per URL)."""
    cutoff = timezone.now() - timedelta(hours=max(1, recheck_after_hours))
    refs = list(
        NoteReference.objects.filter(Q(last_checked_at__isnull=True) | Q(last_checked_at__lt=cutoff))
        .order_by("last_checked_at", "id")[: max(1, batch_size)]
    )
    if not refs:
        return {"checked": 0, "ok": 0, "broken": 0, "unchecked": 0}

    url_cache: dict[str, tuple[str, int | None]] = {}
    counts = {"checked": 0, "ok": 0, "broken": 0, "unchecked": 0}
    now = timezone.now()

    for ref in refs:
        if ref.url not in url_cache:
            url_cache[ref.url] = check_reference_url_health(ref.url)
        health_status, http_status = url_cache[ref.url]
        ref.health_status = health_status
        ref.http_status = http_status
        ref.last_checked_at = now
        counts["checked"] += 1
        counts[health_status] += 1

    NoteReference.objects.bulk_update(
        refs,
        ["health_status", "http_status", "last_checked_at"],
    )
    return counts
