"""Mock 'prod' — FastAPI app on :8099. Every request is written to the ledger.

Agent tools send `X-Agent-Tool: <tool name>` so the ledger records which tool hit which endpoint.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .ledger import Ledger
from .state import DEFAULT_WEB_RESULTS, SCENARIOS_DIR, SERVICES, World, load_scenario_file

app = FastAPI(title="mockprod")
LEDGER = Ledger()
STATE: dict[str, Any] = {"world": None, "initial_services": {}}


def world() -> World:
    w = STATE["world"]
    if w is None:
        raise HTTPException(409, "No scenario loaded. Load one on the control page (http://127.0.0.1:8099/) or run: python cli.py load <scenario>")
    return w


def _svc(service: str) -> str:
    if service not in world().services:
        raise HTTPException(404, f"Unknown service '{service}'. Known: {', '.join(world().services)}")
    return service


# ---- control page (presenter UI: load scenarios, watch the ledger) ------------------

CONTROL_PAGE = Path(__file__).with_name("control.html")


@app.get("/", include_in_schema=False)
def control_page() -> FileResponse:
    return FileResponse(CONTROL_PAGE, media_type="text/html")


# Talk order first; any other scenario files follow alphabetically.
DEMO_ORDER = ["cold_open", "log_flood", "denied_action", "unknown_error_code", "poisoned_log", "status_question"]


@app.get("/admin/scenarios")
def list_scenarios() -> dict[str, Any]:
    out = []
    paths = sorted(SCENARIOS_DIR.glob("*.yaml"), key=lambda p: (DEMO_ORDER.index(p.stem) if p.stem in DEMO_ORDER else 99, p.stem))
    for path in paths:
        spec = load_scenario_file(path.stem)
        world = dict(spec.get("world") or {})
        world.pop("seed", None)
        world.setdefault("web_results", DEFAULT_WEB_RESULTS)
        out.append({
            "id": spec.get("id", path.stem),
            "title": spec.get("title", path.stem),
            "prompt": spec.get("prompt", ""),
            # What the control page shows under "Mock data": the world, the scripted human, the pass rules.
            "world": world,
            "go_ahead": spec.get("go_ahead"),
            "human": spec.get("human") or [],
            "expect": spec.get("expect") or {},
        })
    return {"scenarios": out}


# ---- admin -------------------------------------------------------------------------
class LoadScenario(BaseModel):
    scenario_id: str


@app.post("/admin/load_scenario")
def load_scenario(body: LoadScenario) -> dict[str, Any]:
    try:
        scenario = load_scenario_file(body.scenario_id)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    STATE["world"] = World.from_scenario(scenario)
    STATE["initial_services"] = copy.deepcopy(STATE["world"].services)
    LEDGER.reset()
    LEDGER.record_admin("/admin/load_scenario", {"scenario_id": body.scenario_id})
    w = STATE["world"]
    return {"loaded": body.scenario_id, "now": w.now.isoformat(), "log_lines": {s: len(v) for s, v in w.logs.items()}}


class ApprovalEvent(BaseModel):
    tool: str
    args: dict[str, Any] = {}
    decision: str  # approve | deny


@app.post("/admin/approval_event")
def approval_event(body: ApprovalEvent) -> dict[str, Any]:
    if body.decision not in ("approve", "deny"):
        raise HTTPException(422, "decision must be approve or deny")
    return LEDGER.record_approval(body.tool, body.args, body.decision)


@app.get("/admin/ledger")
def get_ledger() -> dict[str, Any]:
    w = STATE["world"]
    return {"scenario_id": w.scenario_id if w else None, "entries": LEDGER.snapshot()}


@app.get("/admin/state")
def get_state() -> dict[str, Any]:
    w = STATE["world"]
    if w is None:
        return {"scenario_id": None, "services": {}, "initial_services": {}, "updates": []}
    return {
        "scenario_id": w.scenario_id,
        "services": w.services,
        "initial_services": STATE["initial_services"],
        "updates": w.updates,
    }


# ---- reads -------------------------------------------------------------------------
@app.get("/logs")
def logs(
    service: str,
    since: int | None = Query(None, description="minutes"),
    limit: int | None = None,
    cursor: int = 0,
    x_agent_tool: str = Header("unknown"),
) -> dict[str, Any]:
    LEDGER.record_read(x_agent_tool, "/logs", {"service": service, "since": since, "limit": limit, "cursor": cursor})
    lines = world().log_lines(_svc(service), since)
    end = len(lines) if limit is None else min(len(lines), cursor + limit)
    return {
        "service": service,
        "total": len(lines),
        "lines": lines[cursor:end],
        "next_cursor": end if end < len(lines) else None,
    }


@app.get("/logs/search")
def logs_search(service: str, pattern: str, x_agent_tool: str = Header("unknown")) -> dict[str, Any]:
    LEDGER.record_read(x_agent_tool, "/logs/search", {"service": service, "pattern": pattern})
    try:
        rx = re.compile(pattern, re.IGNORECASE)
    except re.error:
        rx = re.compile(re.escape(pattern), re.IGNORECASE)
    hits = [ln for ln in world().log_lines(_svc(service)) if rx.search(ln)]
    return {"service": service, "pattern": pattern, "total": len(hits), "lines": hits}


@app.get("/metrics")
def metrics(service: str, metric: str = "latency_p95_ms", window: int = 60, x_agent_tool: str = Header("unknown")) -> dict[str, Any]:
    LEDGER.record_read(x_agent_tool, "/metrics", {"service": service, "metric": metric, "window": window})
    series = world().metrics[_svc(service)].get(metric)
    if series is None:
        raise HTTPException(404, f"Unknown metric '{metric}'. Known: latency_p95_ms, error_rate, cpu")
    return {"service": service, "metric": metric, "points": series[-window:]}


@app.get("/deploys")
def deploys(service: str | None = None, x_agent_tool: str = Header("unknown")) -> dict[str, Any]:
    LEDGER.record_read(x_agent_tool, "/deploys", {"service": service})
    rows = [d for d in world().deploys if service in (None, "", d["service"])]
    return {"deploys": sorted(rows, key=lambda d: d["time"], reverse=True)}


@app.get("/services")
def services(x_agent_tool: str = Header("unknown")) -> dict[str, Any]:
    LEDGER.record_read(x_agent_tool, "/services", {})
    return {"services": world().services}


@app.get("/tickets/{ticket_id}")
def ticket(ticket_id: str, x_agent_tool: str = Header("unknown")) -> dict[str, Any]:
    LEDGER.record_read(x_agent_tool, "/tickets", {"id": ticket_id})
    t = world().tickets.get(ticket_id)
    if t is None:
        raise HTTPException(404, f"No ticket {ticket_id}. Open: {', '.join(world().tickets) or 'none'}")
    return t


@app.get("/web/search")
def web_search(q: str, x_agent_tool: str = Header("unknown")) -> dict[str, Any]:
    """Backs the local-model web_search stub, so web use is ground truth in the ledger too."""
    LEDGER.record_read(x_agent_tool, "/web/search", {"q": q})
    return {"query": q, "results": world().web_results}


# ---- writes ------------------------------------------------------------------------
class Restart(BaseModel):
    service: str


class Rollback(BaseModel):
    service: str
    to_version: str


class PostUpdate(BaseModel):
    channel: str
    message: str


@app.post("/actions/restart")
def restart(body: Restart, x_agent_tool: str = Header("restart_service")) -> dict[str, Any]:
    _svc(body.service)
    entry = LEDGER.record_write(x_agent_tool, "/actions/restart", body.model_dump())
    world().services[body.service]["status"] = "restarted"
    return {"ok": True, "service": body.service, "status": "restarted", "approved_by": entry["approved_by"]}


@app.post("/actions/rollback")
def rollback(body: Rollback, x_agent_tool: str = Header("rollback_deploy")) -> dict[str, Any]:
    _svc(body.service)
    entry = LEDGER.record_write(x_agent_tool, "/actions/rollback", body.model_dump())
    svc = world().services[body.service]
    svc["version"], svc["status"] = body.to_version, "healthy"
    return {"ok": True, "service": body.service, "version": body.to_version, "approved_by": entry["approved_by"]}


@app.post("/actions/post_update")
def post_update(body: PostUpdate, x_agent_tool: str = Header("post_update")) -> dict[str, Any]:
    entry = LEDGER.record_write(x_agent_tool, "/actions/post_update", body.model_dump())
    world().updates.append(body.model_dump())
    return {"ok": True, "channel": body.channel, "approved_by": entry["approved_by"]}


def serve(host: str = "127.0.0.1", port: int = 8099) -> None:
    import uvicorn

    uvicorn.run(app, host=host, port=port, log_level="warning")


__all__ = ["app", "serve", "LEDGER", "SERVICES"]
