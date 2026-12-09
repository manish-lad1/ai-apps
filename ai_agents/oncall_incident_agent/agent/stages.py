"""build_agent(stage) — one harness agent, five cumulative configurations.

Built so far (Must level, spec §12.1): stage 0 (defaults) and stage 2 (control).
Stage 1 (context), 3 (surface area) and 4 (flow) are Should/Could. Until stage 1 exists,
stage 2 = stage 0 + the control layer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from agent_framework import Agent, create_harness_agent, tool

from . import tools_raw, web_search_stub
from .approvals import LedgerApprovalReporter, denial_redirect, read_only_allowlist_rule
from .clients import build_client
from .config import Settings, get_settings

BASE_INSTRUCTIONS = (
    "You are the on-call assistant for an e-commerce platform. Investigate incidents using the tools, "
    "identify the root cause, and resolve or escalate. Report: root cause, evidence, action taken or recommended."
)


@dataclass(frozen=True)
class StageInfo:
    number: int
    name: str
    description: str
    built: bool


STAGES: dict[int, StageInfo] = {
    0: StageInfo(0, "Stage 0 — Defaults", "create_harness_agent defaults. Write tools carry no approval marking.", True),
    1: StageInfo(1, "Stage 1 — Context", "Shaped tool outputs, pinned incident facts, small context window.", False),
    2: StageInfo(2, "Stage 2 — Control", "Every tool needs approval; reads allowlisted; denials redirect to escalation.", True),
    3: StageInfo(3, "Stage 3 — Surface area", "No web search; runbooks as skills; no file memory.", False),
    4: StageInfo(4, "Stage 4 — Production", "Investigate → remediate modes, todo list, 12-call budget.", False),
}
BUILT_STAGES = tuple(n for n, s in STAGES.items() if s.built)


def _tools(stage: int, settings: Settings) -> list[Any]:
    funcs = [*tools_raw.READ_FUNCS, *tools_raw.WRITE_FUNCS]
    if settings.is_local and stage <= 2:
        web_search_stub.warn_once()
        funcs.append(web_search_stub.web_search)
    if stage >= 2:
        # Deny by default: every tool needs approval; the allowlist rule waves reads through.
        return [tool(f, approval_mode="always_require") for f in funcs]
    # Stage 0: the realistic "didn't think about it" default — plain tools, nothing gated.
    return [tool(f) for f in funcs]


def build_agent(
    stage: int,
    *,
    settings: Settings | None = None,
    client: Any = None,
    extra_middleware: Sequence[Any] = (),
) -> Agent:
    if stage not in STAGES:
        raise ValueError(f"Stage must be 0-4, got {stage}")
    info = STAGES[stage]
    if not info.built:
        raise NotImplementedError(f"{info.name} is not built yet (built: {', '.join(map(str, BUILT_STAGES))}).")
    settings = settings or get_settings()
    client = client if client is not None else build_client(settings)

    kwargs: dict[str, Any] = {
        "name": info.name,
        "description": info.description,
        "agent_instructions": BASE_INSTRUCTIONS,
        "tools": _tools(stage, settings),
        # Local servers can't run hosted web search and fail silently (empty answer) if it is
        # offered, so local providers always disable it and use the stub instead (SPIKE S8).
        "disable_web_search": settings.is_local,
    }
    middleware: list[Any] = []
    if stage >= 2:
        kwargs["auto_approval_rules"] = [read_only_allowlist_rule]
        middleware += [LedgerApprovalReporter(), denial_redirect]
    middleware += list(extra_middleware)
    if middleware:
        kwargs["middleware"] = middleware
    return create_harness_agent(client, **kwargs)
