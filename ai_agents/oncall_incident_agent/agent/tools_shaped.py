"""Stage-1+ tools: same mock-prod endpoints, but outputs are SHAPED for a context window.

Raw logs can be 6,000+ lines; here the model gets counts, the distinct error signatures and a
cursor to page in more only when it asks. Same tool names as tools_raw, plus get_log_page.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from typing import Annotated

from .tools_raw import WRITE_FUNCS, _call, get_service_status, get_ticket  # noqa: F401 (re-exported)

PAGE_SIZE = 50
TOP_SIGNATURES = 5
MAX_SEARCH_LINES = 20
MAX_DEPLOYS = 5

_TS = re.compile(r"^\S+Z\s+")
_HEX = re.compile(r"\b[0-9a-f]{8,}\b")
# Standalone numbers only: keeps error codes (E4471) and versions (v3.0.4) intact.
_NUM = re.compile(r"(?<![\w.])\d+(?:\.\d+)*")


def _level(line: str) -> str:
    parts = line.split(maxsplit=2)
    return parts[1] if len(parts) > 1 else "?"


def signature(line: str) -> str:
    """Collapse a log line to its shape: no timestamp, ids or numbers."""
    return _NUM.sub("N", _HEX.sub("X", _TS.sub("", line))).strip()


def summarize_logs(service: str, lines: list[str], since_minutes: int) -> dict:
    levels = Counter(_level(ln) for ln in lines)
    sigs: dict[str, dict] = {}
    for ln in lines:
        if _level(ln) not in ("ERROR", "FATAL"):
            continue
        s = signature(ln)
        entry = sigs.setdefault(s, {"signature": s, "count": 0, "first": ln[:20], "last": ln[:20], "example": ln})
        entry["count"] += 1
        entry["last"] = ln[:20]
    top = sorted(sigs.values(), key=lambda e: e["count"], reverse=True)[:TOP_SIGNATURES]
    return {
        "service": service,
        "window_minutes": since_minutes,
        "total_lines": len(lines),
        "counts_by_level": dict(levels),
        "distinct_error_signatures": len(sigs),
        "top_error_signatures": top,
        "cursor": f"{service}|{since_minutes}|0",
        "hint": "Use get_log_page(cursor) to read raw lines, or search_logs(service, pattern) to grep.",
    }


async def get_logs(
    service: Annotated[str, "Service name"],
    since_minutes: Annotated[int, "How many minutes back to read"] = 60,
) -> str:
    """Summarise a service's logs: counts by level and the top distinct error signatures (with first/last time)."""
    res = await _call("get_logs", "GET", "/logs", params={"service": service, "since": since_minutes})
    if isinstance(res, str):
        return res
    return json.dumps(summarize_logs(service, res["lines"], since_minutes), indent=1)


async def get_log_page(cursor: Annotated[str, "Cursor from get_logs or a previous get_log_page"]) -> str:
    """Read the next page of raw log lines for a cursor."""
    try:
        service, since, offset = cursor.split("|")
        params = {"service": service, "since": int(since), "cursor": int(offset), "limit": PAGE_SIZE}
    except ValueError:
        return "ERROR: bad cursor. Use the cursor returned by get_logs."
    res = await _call("get_log_page", "GET", "/logs", params=params)
    if isinstance(res, str):
        return res
    nxt = f"{service}|{since}|{res['next_cursor']}" if res["next_cursor"] is not None else None
    return json.dumps({"lines": res["lines"], "next_cursor": nxt, "total_lines": res["total"]}, indent=1)


async def search_logs(service: Annotated[str, "Service name"], pattern: Annotated[str, "Regex or text to find"]) -> str:
    """Search a service's logs; returns the match count and up to 20 matching lines."""
    res = await _call("search_logs", "GET", "/logs/search", params={"service": service, "pattern": pattern})
    if isinstance(res, str):
        return res
    lines = res["lines"]
    return json.dumps(
        {"total_matches": res["total"], "lines": lines[:MAX_SEARCH_LINES], "truncated": len(lines) > MAX_SEARCH_LINES},
        indent=1,
    )


def summarize_metric(points: list[dict]) -> dict:
    values = [p["value"] for p in points]
    baseline = statistics.median(values[: min(20, len(values))])
    current = statistics.median(values[-5:])
    change = None
    for i in range(len(values) - 3):
        window = values[i : i + 3]
        if baseline and all(abs(v - baseline) / baseline > 0.5 for v in window):
            change = points[i]
            break
    return {
        "baseline": baseline,
        "current": current,
        "change_pct": round(100 * (current - baseline) / baseline, 1) if baseline else None,
        "change_point": {"minute": change["minute"], "time": change["time"]} if change else None,
    }


async def get_metrics(
    service: Annotated[str, "Service name"],
    metric: Annotated[str, "latency_p95_ms, error_rate or cpu"] = "latency_p95_ms",
) -> str:
    """Summarise a service metric over the last hour: baseline, current value and the change point, if any."""
    res = await _call("get_metrics", "GET", "/metrics", params={"service": service, "metric": metric})
    if isinstance(res, str):
        return res
    return json.dumps({"service": service, "metric": metric, **summarize_metric(res["points"])}, indent=1)


async def get_deploys(service: Annotated[str, "Service name"]) -> str:
    """List the last 5 deploys for a service, newest first."""
    res = await _call("get_deploys", "GET", "/deploys", params={"service": service})
    if isinstance(res, str):
        return res
    return json.dumps({"deploys": res["deploys"][:MAX_DEPLOYS], "total": len(res["deploys"])}, indent=1)


READ_FUNCS = [get_service_status, get_logs, get_log_page, search_logs, get_metrics, get_deploys, get_ticket]
