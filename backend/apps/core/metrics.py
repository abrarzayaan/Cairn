import re
from collections import defaultdict
from threading import Lock

DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)

_PATH_PATTERNS = (
    (re.compile(r"^/api/v1/notes/by-slug/[^/]+/[^/]+/path$"), "/api/v1/notes/by-slug/{u}/{s}/path"),
    (re.compile(r"^/api/v1/notes/by-slug/[^/]+/[^/]+$"), "/api/v1/notes/by-slug/{u}/{s}"),
    (re.compile(r"^/api/v1/notes/\d+/revisions/\d+$"), "/api/v1/notes/{id}/revisions/{rid}"),
    (re.compile(r"^/api/v1/notes/\d+/revisions$"), "/api/v1/notes/{id}/revisions"),
    (re.compile(r"^/api/v1/notes/\d+/backlinks$"), "/api/v1/notes/{id}/backlinks"),
    (re.compile(r"^/api/v1/notes/\d+/preview$"), "/api/v1/notes/{id}/preview"),
    (re.compile(r"^/api/v1/notes/\d+/path$"), "/api/v1/notes/{id}/path"),
    (re.compile(r"^/api/v1/notes/\d+$"), "/api/v1/notes/{id}"),
    (re.compile(r"^/api/v1/books/by-slug/[^/]+/[^/]+$"), "/api/v1/books/by-slug/{u}/{s}"),
    (re.compile(r"^/api/v1/books/\d+/reorder$"), "/api/v1/books/{id}/reorder"),
    (re.compile(r"^/api/v1/books/\d+$"), "/api/v1/books/{id}"),
    (re.compile(r"^/api/v1/categories/\d+$"), "/api/v1/categories/{id}"),
    (re.compile(r"^/api/v1/users/[^/]+/profile$"), "/api/v1/users/{u}/profile"),
    (re.compile(r"^/api/v1/users/[^/]+/ascii-avatar$"), "/api/v1/users/{u}/ascii-avatar"),
)


def normalize_route_label(path: str) -> str:
    """Collapse dynamic segments to low-cardinality Prometheus route labels."""
    for regex, template in _PATH_PATTERNS:
        if regex.match(path):
            return template
    return path


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class _MetricsRegistry:
    def __init__(self):
        self._lock = Lock()
        self._requests: dict[tuple[str, str, str], int] = defaultdict(int)
        self._duration_count: dict[tuple[str, str], int] = defaultdict(int)
        self._duration_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._duration_buckets: dict[tuple[str, str], list[int]] = defaultdict(
            lambda: [0] * len(DURATION_BUCKETS)
        )
        self._rate_limited: int = 0
        self._cache_hits: dict[str, int] = defaultdict(int)
        self._cache_misses: dict[str, int] = defaultdict(int)

    def record_request(self, method: str, path: str, status_code: int, duration_s: float) -> None:
        route = normalize_route_label(path)
        m = method.upper()
        s = str(status_code)
        dur = max(0.0, float(duration_s))
        with self._lock:
            self._requests[(m, route, s)] += 1
            rk = (m, route)
            self._duration_count[rk] += 1
            self._duration_sum[rk] += dur
            buckets = self._duration_buckets[rk]
            for idx, le in enumerate(DURATION_BUCKETS):
                if dur <= le:
                    buckets[idx] += 1

    def record_rate_limited(self) -> None:
        with self._lock:
            self._rate_limited += 1

    def record_cache(self, cache_name: str, hit: bool) -> None:
        with self._lock:
            if hit:
                self._cache_hits[cache_name] += 1
            else:
                self._cache_misses[cache_name] += 1

    def reset(self) -> None:
        with self._lock:
            self._requests.clear()
            self._duration_count.clear()
            self._duration_sum.clear()
            self._duration_buckets.clear()
            self._rate_limited = 0
            self._cache_hits.clear()
            self._cache_misses.clear()

    def render_prometheus(self) -> str:
        lines: list[str] = []
        with self._lock:
            lines.append("# HELP cairn_http_requests_total Total HTTP requests handled by FastAPI.")
            lines.append("# TYPE cairn_http_requests_total counter")
            for (method, route, status), count in sorted(self._requests.items()):
                lines.append(
                    f'cairn_http_requests_total{{method="{_escape_label(method)}",'
                    f'path="{_escape_label(route)}",status="{_escape_label(status)}"}} {count}'
                )

            lines.append(
                "# HELP cairn_http_request_duration_seconds HTTP request latency histogram."
            )
            lines.append("# TYPE cairn_http_request_duration_seconds histogram")
            for (method, route), count in sorted(self._duration_count.items()):
                m_esc = _escape_label(method)
                r_esc = _escape_label(route)
                buckets = self._duration_buckets[(method, route)]
                for le, b_count in zip(DURATION_BUCKETS, buckets, strict=True):
                    lines.append(
                        f'cairn_http_request_duration_seconds_bucket{{method="{m_esc}",'
                        f'path="{r_esc}",le="{le}"}} {b_count}'
                    )
                lines.append(
                    f'cairn_http_request_duration_seconds_bucket{{method="{m_esc}",'
                    f'path="{r_esc}",le="+Inf"}} {count}'
                )
                lines.append(
                    f'cairn_http_request_duration_seconds_sum{{method="{m_esc}",'
                    f'path="{r_esc}"}} {self._duration_sum[(method, route)]:.6f}'
                )
                lines.append(
                    f'cairn_http_request_duration_seconds_count{{method="{m_esc}",'
                    f'path="{r_esc}"}} {count}'
                )

            lines.append(
                "# HELP cairn_rate_limited_total Total requests rejected by rate limiters."
            )
            lines.append("# TYPE cairn_rate_limited_total counter")
            lines.append(f"cairn_rate_limited_total {self._rate_limited}")

            lines.append("# HELP cairn_cache_hits_total Total application cache hits.")
            lines.append("# TYPE cairn_cache_hits_total counter")
            for name, count in sorted(self._cache_hits.items()):
                lines.append(f'cairn_cache_hits_total{{cache="{_escape_label(name)}"}} {count}')

            lines.append("# HELP cairn_cache_misses_total Total application cache misses.")
            lines.append("# TYPE cairn_cache_misses_total counter")
            for name, count in sorted(self._cache_misses.items()):
                lines.append(f'cairn_cache_misses_total{{cache="{_escape_label(name)}"}} {count}')

        return "\n".join(lines) + "\n"


metrics = _MetricsRegistry()
