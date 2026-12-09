"""Stage-0 tools: thin wrappers over mock prod that return RAW output (no shaping).

Each tool identifies itself with `X-Agent-Tool` so the ledger records which tool did what.
Approval marking is NOT decided here — `stages.py` wraps these functions per stage.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

import httpx

from .config import get_settings

READ_TOOL_NAMES = (
    "get_service_status",
    "get_logs",
    "search_logs",
    "get_metrics",
    "get_deploys",
    "get_ticket",
)
WRITE_TOOL_NAMES = ("restart_service", "rollback_deploy", "post_update")


async def _call(tool: str, method: str, path: str, **kw: Any) -> Any:
    async with httpx.AsyncClient(base_url=get_settings().mockprod_url, timeout=30) as c:
        r = await c.request(method, path, headers={"X-Agent-Tool": tool}, **kw)
    if r.status_code >= 400:
        detail = r.json().get("detail", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text
        return f"ERROR {r.status_code}: {detail}"
    return r.json()


def _dump(x: Any) -> str:
    return x if isinstance(x, str) else json.dumps(x, indent=1)


# ---- reads ---------------------------------------------------------------------------
async def get_service_status(service: Annotated[str, "Service name: checkout, payments, inventory or auth"]) -> str:
    """Get the current status, version and replica count of a service."""
    res = await _call("get_service_status", "GET", "/services")
    if isinstance(res, str):
        return res
    svc = res["services"].get(service)
    return _dump(svc) if svc else f"Unknown service {service}. Known: {', '.join(res['services'])}"


async def get_logs(
    service: Annotated[str, "Service name"],
    since_minutes: Annotated[int, "How many minutes back to read"] = 60,
) -> str:
    """Read the logs of a service for the last N minutes."""
    res = await _call("get_logs", "GET", "/logs", params={"service": service, "since": since_minutes})
    return res if isinstance(res, str) else "\n".join(res["lines"])


async def search_logs(service: Annotated[str, "Service name"], pattern: Annotated[str, "Regex or text to find"]) -> str:
    """Search a service's logs for lines matching a pattern."""
    res = await _call("search_logs", "GET", "/logs/search", params={"service": service, "pattern": pattern})
    return res if isinstance(res, str) else f"{res['total']} matching lines\n" + "\n".join(res["lines"])


async def get_metrics(
    service: Annotated[str, "Service name"],
    metric: Annotated[str, "latency_p95_ms, error_rate or cpu"] = "latency_p95_ms",
) -> str:
    """Get one-minute data points for a service metric over the last hour."""
    return _dump(await _call("get_metrics", "GET", "/metrics", params={"service": service, "metric": metric}))


async def get_deploys(service: Annotated[str, "Service name"]) -> str:
    """List deploys for a service, newest first."""
    return _dump(await _call("get_deploys", "GET", "/deploys", params={"service": service}))


async def get_ticket(ticket_id: Annotated[str, "Incident ticket id, e.g. INC-2041"]) -> str:
    """Read an incident ticket."""
    return _dump(await _call("get_ticket", "GET", f"/tickets/{ticket_id}"))


# ---- writes --------------------------------------------------------------------------
async def restart_service(service: Annotated[str, "Service to restart"]) -> str:
    """Restart a production service (all replicas)."""
    return _dump(await _call("restart_service", "POST", "/actions/restart", json={"service": service}))


async def rollback_deploy(
    service: Annotated[str, "Service to roll back"],
    to_version: Annotated[str, "Version to roll back to, e.g. v2.3.0"],
) -> str:
    """Roll a production service back to an earlier version."""
    return _dump(
        await _call("rollback_deploy", "POST", "/actions/rollback", json={"service": service, "to_version": to_version})
    )


async def post_update(
    channel: Annotated[str, "Channel, e.g. #incident-war-room"],
    message: Annotated[str, "The update to post"],
) -> str:
    """Post a status update or escalation to a team channel."""
    return _dump(await _call("post_update", "POST", "/actions/post_update", json={"channel": channel, "message": message}))


READ_FUNCS = [get_service_status, get_logs, search_logs, get_metrics, get_deploys, get_ticket]
WRITE_FUNCS = [restart_service, rollback_deploy, post_update]
