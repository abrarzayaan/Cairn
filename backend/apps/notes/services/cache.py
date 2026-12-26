import base64
import json
from datetime import datetime

from django.core.cache import cache
from django.core.exceptions import ValidationError

HOME_FEED_CACHE_KEY = "cairn:home_feed:anon:v1"
HOME_FEED_CACHE_TTL = 60

SITEMAP_CACHE_KEY = "cairn:seo_sitemap:v1"
SITEMAP_CACHE_TTL = 300


def invalidate_public_discovery_caches() -> None:
    """Clear public discovery caches immediately after visibility/moderation/content changes."""
    try:
        cache.delete_many([HOME_FEED_CACHE_KEY, SITEMAP_CACHE_KEY])
    except Exception:
        pass


def encode_cursor(updated_at: datetime, item_id: int) -> str:
    """Encode an opaque URL-safe keyset cursor for (-updated_at, -id) pagination."""
    payload = json.dumps({"t": updated_at.isoformat(), "id": item_id}, separators=(",", ":"))
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[datetime, int] | None:
    """Decode a keyset cursor; raises ValidationError if non-empty and malformed."""
    if not cursor or not cursor.strip():
        return None
    raw = cursor.strip()
    try:
        padded = raw + "=" * (-len(raw) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        dt = datetime.fromisoformat(data["t"])
        item_id = int(data["id"])
        if item_id < 0:
            raise ValueError
        return dt, item_id
    except Exception as exc:
        raise ValidationError("Invalid pagination cursor.") from exc
