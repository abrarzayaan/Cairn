import ipaddress
import os
import time
from collections import defaultdict, deque
from threading import Lock

from django.conf import settings
from fastapi import HTTPException, Request, status

try:
    import redis as redis_lib
except ImportError:  # pragma: no cover - optional dependency in dev
    redis_lib = None


def _is_trusted_proxy(ip_str: str) -> bool:
    trusted_list = getattr(settings, "TRUSTED_PROXY_IPS", ["127.0.0.1", "::1"])
    if "*" in trusted_list:
        return True
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    for entry in trusted_list:
        try:
            if "/" in entry:
                if ip_obj in ipaddress.ip_network(entry, strict=False):
                    return True
            elif ip_obj == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False


def get_client_ip(request: Request) -> str:
    """Resolve real client IP safely behind trusted reverse proxies (prevents IP spoofing)."""
    direct_ip = request.client.host if request.client else "unknown"
    if not _is_trusted_proxy(direct_ip):
        return direct_ip

    xff = request.headers.get("x-forwarded-for") or ""
    if xff:
        hops = [h.strip() for h in xff.split(",") if h.strip()]
        valid_hops: list[str] = []
        for hop in hops:
            try:
                ipaddress.ip_address(hop)
                valid_hops.append(hop)
            except ValueError:
                continue
        # Walk right-to-left skipping trusted proxies; first untrusted IP is the client
        for hop in reversed(valid_hops):
            if not _is_trusted_proxy(hop):
                return hop
        if valid_hops:
            return valid_hops[0]

    x_real_ip = (request.headers.get("x-real-ip") or "").strip()
    if x_real_ip:
        try:
            ipaddress.ip_address(x_real_ip)
            return x_real_ip
        except ValueError:
            pass

    return direct_ip


def _get_redis_client():
    """Return a Redis client if REDIS_URL is configured and reachable, else None."""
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
        return client
    except Exception:
        return None


class SlidingWindowRateLimiter:
    """Sliding window rate limiter using Redis when configured, with in-memory fallback."""

    def __init__(self, max_requests: int, window_seconds: int = 60, namespace: str = "rl"):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.namespace = namespace
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()
        self._redis = _get_redis_client()

    def _raise_limited(self) -> None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error": {
                    "code": "rate_limited",
                    "message": "Too many requests. Please slow down.",
                }
            },
        )

    def _check_redis(self, key: str) -> bool:
        """Check and record hit in Redis sorted set. Returns False if Redis fails."""
        if self._redis is None:
            return False
        now = time.time()
        cutoff = now - self.window_seconds
        redis_key = f"cairn:{self.namespace}:{key}"
        member = f"{now}:{time.monotonic_ns()}"
        try:
            pipe = self._redis.pipeline()
            pipe.zremrangebyscore(redis_key, 0, cutoff)
            pipe.zcard(redis_key)
            _, count = pipe.execute()
            if int(count) >= self.max_requests:
                self._raise_limited()
            pipe = self._redis.pipeline()
            pipe.zadd(redis_key, {member: now})
            pipe.expire(redis_key, self.window_seconds + 5)
            pipe.execute()
            return True
        except HTTPException:
            raise
        except Exception:
            return False

    def check(self, key: str) -> None:
        if self._check_redis(key):
            return

        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                self._raise_limited()
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


# Limits per ARCHITECTURE.md section 12
search_rate_limiter = SlidingWindowRateLimiter(
    max_requests=30, window_seconds=60, namespace="search"
)
write_rate_limiter = SlidingWindowRateLimiter(
    max_requests=60, window_seconds=60, namespace="write"
)
render_rate_limiter = SlidingWindowRateLimiter(
    max_requests=30, window_seconds=60, namespace="render"
)
report_rate_limiter = SlidingWindowRateLimiter(
    max_requests=5, window_seconds=3600, namespace="report"
)
avatar_rate_limiter = SlidingWindowRateLimiter(
    max_requests=60, window_seconds=60, namespace="avatar"
)
global_ip_rate_limiter = SlidingWindowRateLimiter(
    max_requests=300, window_seconds=60, namespace="global_ip"
)
