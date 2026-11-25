"""Request metrics (M7-03): per route template, method and status class, in memory.

The request middleware (`tamka.core.logging`) calls `REGISTRY.observe` once per request with the
matched route's template (`/v1/lessons/{lesson_id}`, never the raw URL: no ids, no query string),
so the number of series is bounded by the number of routes; paths that match no route are one
series, `unmatched`.

- `GET /metrics` renders them in the Prometheus text format: a request counter and a latency
  histogram (`tamka.observability.api`; internal only, docs/11 → Observability).
- `/admin/usage` shows a summary: requests, 4xx and 5xx per route, and p50/p95 over each route's
  most recent `SAMPLES` requests.

Limits: the numbers live in this API process and reset when it restarts (every deploy). Staging
runs 2 uvicorn workers, each with its own numbers; a scrape or a page view sees one of them.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field

# Latency histogram buckets, seconds (Prometheus `le`).
BUCKETS: tuple[float, ...] = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)
SAMPLES = 500  # recent durations kept per route for p50/p95
UNMATCHED = "unmatched"
METHODS = frozenset({"GET", "POST", "PATCH", "PUT", "DELETE", "HEAD", "OPTIONS"})


def status_class(status: int) -> str:
    return f"{status // 100}xx" if 100 <= status < 600 else "other"


@dataclass
class _Series:
    by_status: dict[str, int] = field(default_factory=dict)
    buckets: list[int] = field(default_factory=lambda: [0] * len(BUCKETS))
    count: int = 0
    sum_s: float = 0.0
    recent: deque[float] = field(default_factory=lambda: deque(maxlen=SAMPLES))


@dataclass(frozen=True)
class RouteSummary:
    method: str
    route: str
    requests: int
    errors_4xx: int
    errors_5xx: int
    p50_ms: float | None
    p95_ms: float | None
    samples: int


def percentile(sorted_values: list[float], p: float) -> float | None:
    """Nearest-rank percentile of an ascending list (None when empty)."""
    if not sorted_values:
        return None
    rank = max(1, math.ceil(p * len(sorted_values)))
    return sorted_values[min(rank, len(sorted_values)) - 1]


def _label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _num(value: float) -> str:
    return repr(float(value)) if not float(value).is_integer() else str(int(value))


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._series: dict[tuple[str, str], _Series] = {}
        self.started_at = time.time()

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        method = method.upper() if method.upper() in METHODS else "OTHER"
        key = (method, route or UNMATCHED)
        with self._lock:
            s = self._series.get(key)
            if s is None:
                s = self._series[key] = _Series()
            cls = status_class(status)
            s.by_status[cls] = s.by_status.get(cls, 0) + 1
            for i, bound in enumerate(BUCKETS):
                if seconds <= bound:
                    s.buckets[i] += 1
            s.count += 1
            s.sum_s += seconds
            s.recent.append(seconds)

    def reset(self) -> None:
        with self._lock:
            self._series.clear()
            self.started_at = time.time()

    def summary(self) -> list[RouteSummary]:
        """Per route, busiest first."""
        with self._lock:
            items = [
                (k, s.count, dict(s.by_status), sorted(s.recent)) for k, s in self._series.items()
            ]
        out = []
        for (method, route), count, by_status, recent in items:
            p50, p95 = percentile(recent, 0.5), percentile(recent, 0.95)
            out.append(
                RouteSummary(
                    method=method,
                    route=route,
                    requests=count,
                    errors_4xx=by_status.get("4xx", 0),
                    errors_5xx=by_status.get("5xx", 0),
                    p50_ms=round(p50 * 1000, 1) if p50 is not None else None,
                    p95_ms=round(p95 * 1000, 1) if p95 is not None else None,
                    samples=len(recent),
                )
            )
        out.sort(key=lambda r: (-r.requests, r.route, r.method))
        return out

    def render(self, version: str) -> str:
        """The Prometheus text exposition format (0.0.4)."""
        with self._lock:
            items = sorted(
                (k, dict(s.by_status), list(s.buckets), s.count, s.sum_s)
                for k, s in self._series.items()
            )
        lines = [
            "# HELP tamka_http_requests_total HTTP requests by method, route template and status"
            " class.",
            "# TYPE tamka_http_requests_total counter",
        ]
        for (method, route), by_status, _, _, _ in items:
            for cls in sorted(by_status):
                labels = f'method="{_label(method)}",route="{_label(route)}",status="{cls}"'
                lines.append(f"tamka_http_requests_total{{{labels}}} {by_status[cls]}")
        lines += [
            "# HELP tamka_http_request_duration_seconds HTTP request latency by method and route"
            " template.",
            "# TYPE tamka_http_request_duration_seconds histogram",
        ]
        for (method, route), _, buckets, count, sum_s in items:
            base = f'method="{_label(method)}",route="{_label(route)}"'
            for bound, n in zip(BUCKETS, buckets, strict=True):
                lines.append(
                    f'tamka_http_request_duration_seconds_bucket{{{base},le="{_num(bound)}"}} {n}'
                )
            lines.append(f'tamka_http_request_duration_seconds_bucket{{{base},le="+Inf"}} {count}')
            lines.append(f"tamka_http_request_duration_seconds_sum{{{base}}} {sum_s:.6f}")
            lines.append(f"tamka_http_request_duration_seconds_count{{{base}}} {count}")
        lines += [
            "# HELP tamka_process_start_time_seconds When this API process started (Unix time).",
            "# TYPE tamka_process_start_time_seconds gauge",
            f"tamka_process_start_time_seconds {self.started_at:.3f}",
            "# HELP tamka_build_info The running API version.",
            "# TYPE tamka_build_info gauge",
            f'tamka_build_info{{version="{_label(version)}"}} 1',
        ]
        return "\n".join(lines) + "\n"


REGISTRY = Metrics()
