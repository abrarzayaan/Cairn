import io
import json
import os
import time
from collections import OrderedDict
from threading import Lock
from typing import Any
from urllib.parse import urlparse

import requests
from PIL import Image, ImageOps

try:
    import redis as redis_lib
except ImportError:  # pragma: no cover - optional dependency in dev
    redis_lib = None

BRAILLE_COLS = 24
BRAILLE_ROWS = 12
MAX_AVATAR_BYTES = 512 * 1024  # 512 KB cap for 128px GitHub avatar
MAX_IMAGE_PIXELS = 1_000_000  # 1 MP cap against decompression bombs
CACHE_TTL_SECONDS = 3600  # 1 hour live-sync TTL
NEGATIVE_CACHE_TTL_SECONDS = 120  # 2 min backoff when GitHub is unreachable
MAX_MEMORY_CACHE_ENTRIES = 500
GITHUB_AVATAR_TIMEOUT = (1.2, 2.0)  # (connect, read) seconds — fail fast if GitHub is slow

# Standard Unicode Braille dot bit positions in a 2x4 pixel cell
_BRAILLE_BITS = (
    (0, 0, 0x01),
    (0, 1, 0x02),
    (0, 2, 0x04),
    (1, 0, 0x08),
    (1, 1, 0x10),
    (1, 2, 0x20),
    (0, 3, 0x40),
    (1, 3, 0x80),
)

_mem_cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
_mem_lock = Lock()
_redis_client: Any = None
_redis_initialized = False


def _empty_payload(cols: int = BRAILLE_COLS, rows: int = BRAILLE_ROWS) -> dict[str, Any]:
    return {
        "available": False,
        "light": "",
        "dark": "",
        "cols": cols,
        "rows": rows,
    }


def _get_redis():
    """Return a shared Redis client when REDIS_URL is configured and reachable."""
    global _redis_client, _redis_initialized
    if _redis_initialized:
        return _redis_client
    _redis_initialized = True
    redis_url = os.environ.get("REDIS_URL", "").strip()
    if not redis_url or redis_lib is None:
        return None
    try:
        client = redis_lib.Redis.from_url(
            redis_url,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
            decode_responses=True,
        )
        client.ping()
        _redis_client = client
    except Exception:
        _redis_client = None
    return _redis_client


def _cache_get(key: str) -> dict[str, Any] | None:
    client = _get_redis()
    if client is not None:
        try:
            raw = client.get(key)
            if raw:
                return json.loads(raw)
        except Exception:
            pass

    now = time.monotonic()
    with _mem_lock:
        entry = _mem_cache.get(key)
        if not entry:
            return None
        expires_at, payload = entry
        if expires_at <= now:
            _mem_cache.pop(key, None)
            return None
        _mem_cache.move_to_end(key)
        return payload


def _cache_set(key: str, payload: dict[str, Any], ttl: int) -> None:
    client = _get_redis()
    if client is not None:
        try:
            client.setex(key, ttl, json.dumps(payload))
            return
        except Exception:
            pass

    expires_at = time.monotonic() + ttl
    with _mem_lock:
        _mem_cache[key] = (expires_at, payload)
        _mem_cache.move_to_end(key)
        while len(_mem_cache) > MAX_MEMORY_CACHE_ENTRIES:
            _mem_cache.popitem(last=False)


def clear_avatar_cache() -> None:
    """Clear the in-memory avatar cache (used by tests)."""
    with _mem_lock:
        _mem_cache.clear()


def _bitmap_to_braille(bw_img: Image.Image, cols: int, rows: int, dot_on_zero: bool) -> str:
    """Encode a 1-bit Pillow image of size (cols*2, rows*4) as Unicode Braille lines."""
    pixels = bw_img.load()
    lines: list[str] = []
    for row in range(rows):
        base_y = row * 4
        chars: list[str] = []
        for col in range(cols):
            base_x = col * 2
            mask = 0
            for dx, dy, bit in _BRAILLE_BITS:
                val = pixels[base_x + dx, base_y + dy]
                is_on = (val == 0) if dot_on_zero else (val != 0)
                if is_on:
                    mask |= bit
            chars.append(chr(0x2800 | mask))
        lines.append("".join(chars))
    return "\n".join(lines)


def _render_variant(
    rgba_img: Image.Image,
    bg_rgba: tuple[int, int, int, int],
    cols: int,
    rows: int,
    dot_on_zero: bool,
) -> str:
    """Composite RGBA onto bg, normalize contrast, resize to 2x4 Braille grid, and dither."""
    canvas = Image.new("RGBA", rgba_img.size, bg_rgba)
    composited = Image.alpha_composite(canvas, rgba_img)
    gray = composited.convert("L")
    gray = ImageOps.autocontrast(gray, cutoff=2)
    resized = gray.resize((cols * 2, rows * 4), Image.Resampling.LANCZOS)
    dithered = resized.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    return _bitmap_to_braille(dithered, cols=cols, rows=rows, dot_on_zero=dot_on_zero)


def image_bytes_to_braille(
    image_bytes: bytes,
    cols: int = BRAILLE_COLS,
    rows: int = BRAILLE_ROWS,
) -> dict[str, Any]:
    """Convert raw PNG/JPEG/WebP bytes into light & dark Unicode Braille art variants."""
    if not image_bytes or len(image_bytes) > MAX_AVATAR_BYTES:
        raise ValueError("Avatar image payload is empty or exceeds size limit.")

    prev_max = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            w, h = img.size
            if w <= 0 or h <= 0 or (w * h) > MAX_IMAGE_PIXELS:
                raise ValueError("Avatar image dimensions are out of bounds.")
            rgba = img.convert("RGBA")
    finally:
        Image.MAX_IMAGE_PIXELS = prev_max

    light_art = _render_variant(
        rgba,
        bg_rgba=(255, 255, 255, 255),
        cols=cols,
        rows=rows,
        dot_on_zero=True,
    )
    dark_art = _render_variant(
        rgba,
        bg_rgba=(0, 0, 0, 255),
        cols=cols,
        rows=rows,
        dot_on_zero=False,
    )
    return {
        "available": True,
        "light": light_art,
        "dark": dark_art,
        "cols": cols,
        "rows": rows,
    }


def _is_allowed_github_avatar_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (
        host == "avatars.githubusercontent.com" or host.endswith(".githubusercontent.com")
    )


def _fetch_github_avatar_bytes(github_id: int) -> bytes | None:
    """Safely fetch a small 128px GitHub avatar by numeric github_id (no SSRF)."""
    url = f"https://avatars.githubusercontent.com/u/{int(github_id)}?s=128"
    try:
        with requests.get(
            url,
            timeout=GITHUB_AVATAR_TIMEOUT,
            stream=True,
            allow_redirects=True,
            headers={"User-Agent": "Cairn-Avatar/1.0"},
        ) as resp:
            if resp.status_code != 200:
                return None
            if not _is_allowed_github_avatar_url(resp.url):
                return None
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if not content_type.startswith("image/"):
                return None

            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=8192):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_AVATAR_BYTES:
                    return None
                chunks.append(chunk)
            return b"".join(chunks)
    except Exception:
        return None


def get_github_ascii_avatar(github_id: int | None) -> dict[str, Any]:
    """Return cached light/dark Braille art for a GitHub user ID, or unavailable fallback."""
    if not github_id or github_id <= 0:
        return _empty_payload()

    cache_key = f"cairn:ascii_avatar:v1:{int(github_id)}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    raw_bytes = _fetch_github_avatar_bytes(int(github_id))
    if not raw_bytes:
        fallback = _empty_payload()
        _cache_set(cache_key, fallback, NEGATIVE_CACHE_TTL_SECONDS)
        return fallback

    try:
        payload = image_bytes_to_braille(raw_bytes)
    except Exception:
        fallback = _empty_payload()
        _cache_set(cache_key, fallback, NEGATIVE_CACHE_TTL_SECONDS)
        return fallback

    _cache_set(cache_key, payload, CACHE_TTL_SECONDS)
    return payload
