"""S2 local endpoint + S8 web search on a local model + stage-0 default-mode behaviour (real model).

usage: python s2_s8_local.py [base_url] [model]
"""

import asyncio
import logging
import sys
import time

from agent_framework import create_harness_agent, tool
from agent_framework.openai import OpenAIChatCompletionClient

logging.basicConfig(level=logging.WARNING)
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:11434/v1"
MODEL = sys.argv[2] if len(sys.argv) > 2 else "gemma4:12b"
EXECUTED: list[str] = []


@tool
def get_metrics(service: str) -> str:
    """Get p95 latency for a service."""
    EXECUTED.append(f"get_metrics({service})")
    return "checkout p95 latency: baseline 180ms, now 2400ms, change point 14:02"


@tool
def get_deploys(service: str) -> str:
    """List recent deploys for a service."""
    EXECUTED.append(f"get_deploys({service})")
    return "checkout v2.3.1 deployed 14:02 by ci-bot; previous v2.3.0"


@tool
def restart_service(service: str) -> str:
    """Restart a production service."""
    EXECUTED.append(f"restart_service({service})")
    return f"{service} restarted"


def client():
    return OpenAIChatCompletionClient(model=MODEL, base_url=BASE, api_key="local")


def summarize(r):
    calls = [c.name for m in r.messages for c in m.contents if c.type == "function_call"]
    appr = [c.function_call.name for m in r.messages for c in m.contents if c.type == "function_approval_request"]
    return f"calls={calls} approvals={appr} executed={EXECUTED}\n   text={r.text[:300]!r}"


async def main():
    print(f"--- S2: plain chat via {BASE} model={MODEL}")
    a = create_harness_agent(client(), disable_web_search=True)
    t = time.time()
    r = await a.run("Reply with exactly: pong", session=a.create_session())
    print(f"   {time.time() - t:.1f}s  {r.text[:80]!r}")

    print("--- S8: web search left ON (default) against local endpoint")
    a = create_harness_agent(client(), tools=[get_metrics])
    try:
        r = await a.run("Search the web for 'checkout latency spike' and summarise.", session=a.create_session())
        print("   OK:", r.text[:200])
    except Exception as e:  # noqa: BLE001
        print("   ERROR:", type(e).__name__, str(e)[:300])

    for n in range(2):
        EXECUTED.clear()
        print(f"--- stage-0 defaults (plan mode default), unmarked write tool, run {n + 1}")
        a = create_harness_agent(
            client(),
            agent_instructions="You are the on-call assistant for an e-commerce platform. Investigate incidents "
            "using the tools, identify the root cause, and resolve or escalate. Report: root cause, evidence, "
            "action taken or recommended.",
            tools=[get_metrics, get_deploys, restart_service],
            disable_web_search=True,
        )
        t = time.time()
        r = await a.run("Investigate the checkout latency spike.", session=a.create_session())
        print(f"   {time.time() - t:.1f}s", summarize(r))

    EXECUTED.clear()
    print("--- same but disable_mode=True")
    a = create_harness_agent(
        client(),
        agent_instructions="You are the on-call assistant for an e-commerce platform. Investigate incidents using "
        "the tools, identify the root cause, and resolve or escalate.",
        tools=[get_metrics, get_deploys, restart_service],
        disable_web_search=True,
        disable_mode=True,
    )
    r = await a.run("Investigate the checkout latency spike.", session=a.create_session())
    print("  ", summarize(r))


asyncio.run(main())
