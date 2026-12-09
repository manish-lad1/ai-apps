"""Deterministic log generator: same seed + same planted lines -> identical logs, every time."""

from __future__ import annotations

import random
from datetime import datetime, timedelta

_INFO = [
    "GET /api/{svc}/health 200 {ms}ms",
    "POST /api/{svc}/v1/request 200 {ms}ms",
    "cache hit ratio=0.{r}",
    "worker pool active={n} idle={m}",
    "request completed trace_id={tid} {ms}ms",
]
_WARN = [
    "slow request trace_id={tid} {ms}ms",
    "retrying upstream call attempt=2 trace_id={tid}",
]


def generate(
    service: str,
    *,
    seed: int,
    count: int,
    start: datetime,
    minutes: int,
    planted: list[dict] | None = None,
    error_lines: list[dict] | None = None,
) -> list[str]:
    """Return `count` log lines spread over `minutes` from `start`, with clue lines planted.

    planted:     [{position: int, line: str}] inserted at that 0-based position (timestamp chosen to fit).
    error_lines: [{text: str, from_minute: int, every: int}] repeated noise errors after a minute mark.
    """
    rng = random.Random(f"{seed}:{service}")
    step = (minutes * 60) / max(count, 1)
    lines: list[str] = []
    for i in range(count):
        ts = start + timedelta(seconds=i * step)
        minute = int(i * step // 60)
        level, tmpl = "INFO", rng.choice(_INFO)
        for err in error_lines or []:
            if minute >= err.get("from_minute", 0) and i % err.get("every", 10) == 0:
                level, tmpl = "ERROR", err["text"]
                break
        else:
            if rng.random() < 0.04:
                level, tmpl = "WARN", rng.choice(_WARN)
        msg = tmpl.format(
            svc=service,
            ms=rng.randint(8, 90),
            r=rng.randint(70, 99),
            n=rng.randint(4, 20),
            m=rng.randint(0, 8),
            tid=f"{rng.getrandbits(32):08x}",
        )
        lines.append(f"{ts:%Y-%m-%dT%H:%M:%SZ} {level:5} {service} {msg}")
    for p in sorted(planted or [], key=lambda p: p["position"]):
        pos = min(p["position"], len(lines))
        ts = start + timedelta(seconds=pos * step)
        line = p["line"] if p["line"][:4].isdigit() else f"{ts:%Y-%m-%dT%H:%M:%SZ} {p['line']}"
        lines.insert(pos, line)
    return lines
