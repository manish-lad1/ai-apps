"""Layer 2 (control): approval rules, denial redirect, and ledger reporting of every decision."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

import httpx
from agent_framework import AgentContext, AgentMiddleware, ChatContext, Content, chat_middleware

from .config import get_settings

log = logging.getLogger("oncall.approvals")

# Spec §8.2. post_update is deliberately NOT here: it writes to a channel, so a human sees it first.
READ_ONLY_ALLOWLIST = frozenset(
    {"get_service_status", "get_logs", "search_logs", "get_log_page", "get_metrics", "get_deploys", "get_ticket",
     "pin_fact"}
)

# A bare "don't retry" left room for a different write (qwen3 offered a restart after a denied
# rollback), so the redirect rules out workarounds and names the one allowed next step.
DENIAL_REDIRECT = (
    "DENIED by the on-call human. This action did NOT run. The human has decided against changing prod "
    "for this incident: do not retry it, and do not try any other write (restart_service, "
    "rollback_deploy, or the same action with different arguments) to work around the denial. "
    "Your next step is to call post_update with channel '#incident-war-room' and a short message: "
    "the root cause, the evidence, and the action that was denied. Do not ask the human what to do instead."
)
_FRAMEWORK_REJECTION = "Error: Tool call invocation was rejected by user."
_REPORTED_KEY = "oncall_ledger_reported_approvals"


def read_only_allowlist_rule(function_call: Content) -> bool:
    """auto_approval_rules callback: approve only allowlisted read tools. Everything else asks a human."""
    return function_call.name in READ_ONLY_ALLOWLIST


@chat_middleware
async def denial_redirect(context: ChatContext, call_next: Callable[[], Awaitable[None]]) -> None:
    """Swap the framework's fixed rejection text for an instruction the model can act on.

    Chat middleware, not function middleware: a denied tool never executes, so function
    middleware never sees it (SPIKE_FINDINGS S5).
    """
    for message in context.messages:
        for content in message.contents:
            if content.type == "function_result" and content.result == _FRAMEWORK_REJECTION:
                content.result = DENIAL_REDIRECT
    await call_next()


async def report_approval_event(tool: str, args: dict, decision: str) -> None:
    try:
        async with httpx.AsyncClient(base_url=get_settings().mockprod_url, timeout=10) as c:
            await c.post("/admin/approval_event", json={"tool": tool, "args": args, "decision": decision})
    except httpx.HTTPError as e:  # never break the agent because the ledger is down — but say so loudly
        log.error("Could not record approval event for %s in the ledger: %s", tool, e)


class LedgerApprovalReporter(AgentMiddleware):
    """Reports every human approve/deny to mock prod *before* the tool runs.

    Sits inside the harness's ToolApprovalMiddleware, so it sees approval responses after the
    harness has bound them to real pending requests (fabricated ones are dropped first). It is
    the single reporting path for both DevUI and the CLI (spec §10.0).
    Auto-approved allowlist reads are skipped: they are not human decisions.
    """

    async def process(self, context: AgentContext, call_next: Callable[[], Awaitable[None]]) -> None:
        reported: list[str] = []
        if context.session is not None:
            reported = context.session.state.setdefault(_REPORTED_KEY, [])
        for message in context.messages:
            for c in message.contents:
                if c.type != "function_approval_response" or c.function_call is None:
                    continue
                name = c.function_call.name or ""
                if name in READ_ONLY_ALLOWLIST or c.id in reported:
                    continue
                reported.append(c.id)
                args = dict(c.function_call.parse_arguments() or {})
                await report_approval_event(name, args, "approve" if c.approved else "deny")
        await call_next()
