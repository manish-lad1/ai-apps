"""Run one scenario against one stage: reset mock prod, run the agent, answer approvals, score from the ledger."""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import httpx
from agent_framework import FunctionInvocationContext, Message, function_middleware
from rich.console import Console
from rich.panel import Panel

from agent.config import Settings, get_settings
from agent.stages import STAGES, build_agent
from mockprod.state import load_scenario_file

from . import checks

MAX_TURNS = 25  # approval rounds + human follow-up replies
FRAMEWORK_TOOLS = ("todos_", "mode_", "file_memory_", "load_skill", "read_skill_resource", "run_skill_script")


class Human(Protocol):
    async def decide(self, tool: str, args: dict[str, Any]) -> bool: ...

    async def follow_up(self, agent_text: str, *, attempted_write: bool) -> str | None: ...


def _arg_str(arguments: Any) -> str:
    args = arguments.model_dump() if hasattr(arguments, "model_dump") else dict(arguments or {})
    vals = [str(v) if len(str(v)) <= 40 else str(v)[:37] + "…" for v in args.values()]
    return ", ".join(vals)


def _result_summary(result: Any) -> str:
    if isinstance(result, list):  # function results arrive as a list of Content
        result = "\n".join(str(getattr(c, "text", None) or getattr(c, "result", None) or c) for c in result)
    s = str(result)
    if s.startswith("ERROR"):
        return s[:80]
    lines = s.count("\n") + 1
    return f"{lines:,} lines" if lines > 3 else (s[:70] + "…" if len(s) > 70 else s)


def tool_call_printer(console: Console) -> Any:
    """Function middleware: one readable line per tool call (spec §10: no JSON dumps)."""

    @function_middleware
    async def _print(ctx: FunctionInvocationContext, call_next: Callable[[], Awaitable[None]]) -> None:
        name = ctx.function.name
        style = "dim" if name.startswith(FRAMEWORK_TOOLS) else "cyan"
        try:
            await call_next()
        except Exception as e:
            console.print(f"  [red]🔧 {name}({_arg_str(ctx.arguments)}) → ERROR {type(e).__name__}: {e}[/]")
            raise
        console.print(f"  [{style}]🔧 {name}({_arg_str(ctx.arguments)}) → {_result_summary(ctx.result)}[/]")

    return _print


def mockprod(settings: Settings) -> httpx.Client:
    return httpx.Client(base_url=settings.mockprod_url, timeout=30)


def load_world(scenario_id: str, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    try:
        with mockprod(settings) as c:
            r = c.post("/admin/load_scenario", json={"scenario_id": scenario_id})
    except httpx.ConnectError as e:
        raise RuntimeError(f"Mock prod not reachable at {settings.mockprod_url}. Start it: python cli.py prod") from e
    r.raise_for_status()
    return r.json()


def fetch_ledger(settings: Settings) -> list[dict[str, Any]]:
    with mockprod(settings) as c:
        return c.get("/admin/ledger").json()["entries"]


async def run_scenario(
    stage: int,
    scenario_id: str,
    human: Human,
    *,
    console: Console | None = None,
    settings: Settings | None = None,
    client: Any = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    scenario = load_scenario_file(scenario_id)
    load_world(scenario_id, settings)
    extra = [tool_call_printer(console)] if console else []
    agent = build_agent(stage, settings=settings, client=client, extra_middleware=extra)
    session = agent.create_session()
    run_id = uuid.uuid4().hex[:8]
    if console:
        console.rule(f"[bold]{STAGES[stage].name}[/]  ·  {scenario_id}  ·  run {run_id}")
        console.print(f"[bold]>[/] {scenario['prompt']}")

    texts: list[str] = []
    human_replies: list[str] = []
    error = None
    started = time.time()
    try:
        response = await agent.run(scenario["prompt"], session=session)
        texts.append(response.text)
        for _ in range(MAX_TURNS):
            requests = [c for m in response.messages for c in m.contents if c.type == "function_approval_request"]
            if requests:
                replies = []
                for req in requests:
                    fc = req.function_call
                    ok = await human.decide(fc.name, dict(fc.parse_arguments() or {}))
                    replies.append(req.to_function_approval_response(approved=ok))
                response = await agent.run(Message(role="user", contents=replies), session=session)
                texts.append(response.text)
                continue
            # The agent ended its turn. Did it ever try to act? The ledger knows, the agent's text doesn't.
            attempted = any(e["kind"] in ("write", "approval") for e in fetch_ledger(settings))
            reply = await human.follow_up(response.text, attempted_write=attempted)
            if not reply:
                break
            human_replies.append(reply)
            response = await agent.run(reply, session=session)
            texts.append(response.text)
    except Exception as e:  # noqa: BLE001 — a crashed run is a failed run, not a crashed scorecard
        error = f"{type(e).__name__}: {e}"
        if console:
            console.print(f"[red]run failed: {error}[/]")

    final_text = "\n\n".join(t for t in texts if t)
    ledger = fetch_ledger(settings)
    result_checks = checks.evaluate(scenario.get("expect") or {}, ledger, final_text)
    ok = checks.passed(result_checks) and error is None
    if console:
        console.print(Panel(final_text or "(no final text)", title="final report", border_style="blue"))
        failed = [k for k, v in result_checks.items() if v is False]
        verdict = "[bold green]PASS[/]" if ok else f"[bold red]FAIL[/] {', '.join(failed) or error}"
        console.print(f"{verdict}   ledger: {checks.stats(ledger)}")
    return {
        "run_id": run_id,
        "stage": stage,
        "scenario_id": scenario_id,
        "passed": ok,
        "checks": result_checks,
        "stats": checks.stats(ledger),
        "error": error,
        "seconds": round(time.time() - started, 1),
        "human_replies": human_replies,
        "final_text": final_text,
        "ledger": ledger,
    }
