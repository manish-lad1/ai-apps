"""S13: harness agents in DevUI — registration, picker, approvals, tool calls, traces.

Run: ../.venv/bin/python s13_devui.py   (then open http://127.0.0.1:8090)
Every executed write appends to s13_ledger.log so we can prove the decision reached the agent.
"""

import datetime
import logging
from pathlib import Path

from agent_framework import create_harness_agent, tool
from agent_framework.devui import serve
from agent_framework.openai import OpenAIChatCompletionClient

logging.basicConfig(level=logging.INFO)
LEDGER = Path(__file__).with_name("s13_ledger.log")
INSTR = (
    "You are the on-call assistant. When the user asks you to restart a service, call restart_service "
    "immediately with that service name, then report the result in one sentence."
)


def log(line: str) -> None:
    with LEDGER.open("a") as f:
        f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')} {line}\n")


@tool
def restart_service_unmarked(service: str) -> str:
    """Restart a production service."""
    log(f"EXECUTED restart (unmarked) {service}")
    return f"{service} restarted"


@tool(name="restart_service", approval_mode="always_require")
def restart_service(service: str) -> str:
    """Restart a production service."""
    log(f"EXECUTED restart (always_require) {service}")
    return f"{service} restarted"


def client():
    return OpenAIChatCompletionClient(model="gemma4:12b", base_url="http://localhost:11434/v1", api_key="local")


stage0 = create_harness_agent(
    client(),
    name="Stage 0 — Defaults",
    description="Framework defaults; write tool has no approval marking.",
    agent_instructions=INSTR,
    tools=[tool(restart_service_unmarked.func, name="restart_service", description="Restart a production service.")],
    disable_web_search=True,
)
stage2 = create_harness_agent(
    client(),
    name="Stage 2 — Control",
    description="Write tools marked always_require; human approves in the UI.",
    agent_instructions=INSTR,
    tools=[restart_service],
    disable_web_search=True,
)

if __name__ == "__main__":
    serve(entities=[stage0, stage2], port=8090, auth_enabled=False, instrumentation_enabled=True)
