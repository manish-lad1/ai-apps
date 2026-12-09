"""S9 skills, S10 custom modes, S11 iteration limit, S12 telemetry spans — scripted model."""

import asyncio
import logging
from collections import Counter

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent_framework import (
    AgentModeProvider,
    FunctionInvocationContext,
    SkillsProvider,
    create_harness_agent,
    function_middleware,
    get_agent_mode,
    tool,
)
from agent_framework.observability import configure_otel_providers

from _fake import ScriptedClient, dump_request

logging.basicConfig(level=logging.ERROR)
SPANS = InMemorySpanExporter()
configure_otel_providers(exporters=[SPANS], enable_sensitive_data=True)


@tool
def get_logs(service: str) -> str:
    """Read logs."""
    return "E4471 gateway token expired"


@tool
def restart_service(service: str) -> str:
    """Restart."""
    return "restarted"


def header(t):
    print(f"\n=== {t} ===")


async def s9_skills():
    header("S9 skills_paths: default approval on load_skill")
    client = ScriptedClient([[("load_skill", {"skill_name": "error-code-e4471"})], "cite runbook"])
    agent = create_harness_agent(client, tools=[get_logs], disable_web_search=True, skills_paths=["./skills_spike"])
    s = agent.create_session()
    r = await agent.run("what is E4471?", session=s)
    pend = [c.function_call.name for m in r.messages for c in m.contents if c.type == "function_approval_request"]
    sysmsg = " ".join((c.text or "") for m in client.requests[0] for c in m.contents)
    print("skill advertised in prompt:", "error-code-e4471" in sysmsg, "| pending approvals:", pend)

    header("S9b with SkillsProvider.read_only_tools_auto_approval_rule")
    client = ScriptedClient([[("load_skill", {"skill_name": "error-code-e4471"})], "cite runbook"])
    agent = create_harness_agent(
        client,
        tools=[get_logs],
        disable_web_search=True,
        skills_paths=["./skills_spike"],
        auto_approval_rules=[SkillsProvider.read_only_tools_auto_approval_rule],
    )
    r = await agent.run("what is E4471?", session=agent.create_session())
    last = dump_request(client.requests[-1]).splitlines()[-1]
    print("load_skill result tail:", last[:160])


MODES = {
    "investigate": "Read tools only. Gather evidence from at least two sources and pin facts before proposing a fix. "
    "When you have evidence, call mode_set('remediate').",
    "remediate": "You may now propose and execute write actions.",
}
WRITE_TOOLS = {"restart_service", "rollback_deploy", "post_update"}


@function_middleware
async def mode_gate(ctx: FunctionInvocationContext, call_next):
    session = ctx.kwargs.get("session") if hasattr(ctx, "kwargs") else None
    print("   [gate] fn:", ctx.function.name, "| ctx attrs:", [a for a in ("session", "kwargs", "metadata") if hasattr(ctx, a)])
    await call_next()


async def s10_modes():
    header("S10 custom modes investigate/remediate")
    mode_provider = AgentModeProvider(mode_instructions=MODES, default_mode="investigate")
    client = ScriptedClient(
        [[("mode_get", {})], [("mode_set", {"mode": "remediate"})], [("restart_service", {"service": "x"})], "done"]
    )
    agent = create_harness_agent(
        client, tools=[get_logs, restart_service], disable_web_search=True, mode_provider=mode_provider,
        middleware=[mode_gate],
    )
    s = agent.create_session()
    await agent.run("go", session=s)
    full = " ".join((c.text or "") for m in client.requests[0] for c in m.contents)
    print("mode instructions in prompt:", "at least two sources" in full, "| current-mode line:", "currently operating in the investigate mode" in full)
    print("final mode:", get_agent_mode(s, available_modes=list(MODES)))
    for i, req in enumerate(client.requests[1:3], 1):
        print(f"req{i} tail:", dump_request(req).splitlines()[-1][:140])


async def s11_iterations():
    header("S11 iteration limit via client.function_invocation_configuration")
    client = ScriptedClient([[("get_logs", {"service": "x"})] for _ in range(30)] + ["final"])
    client.function_invocation_configuration["max_function_calls"] = 5
    agent = create_harness_agent(client, tools=[get_logs], disable_web_search=True)
    r = await agent.run("loop", session=agent.create_session())
    calls = sum(1 for req in client.requests[-1:] for m in req for c in m.contents if c.type == "function_result")
    print("model requests:", len(client.requests), "| tool results in last request:", calls,
          "| tools offered on last request:", client.request_options[-1].get("tool_choice"), "| text:", r.text[:60])


async def s12_spans():
    header("S12 span names produced across this script")
    from opentelemetry import trace
    trace.get_tracer_provider().force_flush()
    names = Counter(s.name.split(" ")[0] for s in SPANS.get_finished_spans())
    print(dict(names))
    for s in SPANS.get_finished_spans():
        if s.name.startswith("execute_tool"):
            print("execute_tool attrs:", sorted(k for k in (s.attributes or {}).keys())[:12])
            break
    for s in SPANS.get_finished_spans():
        if s.name.startswith("invoke_agent"):
            print("invoke_agent attrs:", sorted(k for k in (s.attributes or {}).keys())[:14])
            break


async def main():
    for f in (s9_skills, s10_modes, s11_iterations, s12_spans):
        try:
            await f()
        except Exception as e:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            print("EXCEPTION:", type(e).__name__, e)


asyncio.run(main())
