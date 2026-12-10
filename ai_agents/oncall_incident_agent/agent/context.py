"""Layer 1 (context): pinned incident facts that survive compaction.

`before_run` runs once per agent.run, but compaction runs on every model call — so a fact
pinned mid-run would be evicted along with its tool result. Instead the provider adds a chat
middleware that re-injects the pinned block as a system message on EVERY model call
(SPIKE_FINDINGS S7). Facts live in the provider's session state.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from agent_framework import ChatContext, ContextProvider, Message, chat_middleware, tool

SOURCE_ID = "pinned_incident_facts"
BLOCK_HEADER = "## Incident facts (pinned)"
MAX_FACTS = 15
INSTRUCTIONS = (
    "## Pinned facts\n"
    "Older tool results are compacted away during long investigations. As soon as you learn a key fact "
    "(when it started, which version/deploy, the error signature, what you ruled out), call pin_fact with one "
    f"short sentence. Pinned facts are shown to you on every turn under '{BLOCK_HEADER}'. "
    "Include them in your final report."
)


def render_block(facts: list[str]) -> str:
    return BLOCK_HEADER + "\n" + "\n".join(f"- {f}" for f in facts)


class PinnedIncidentFactsProvider(ContextProvider):
    def __init__(self) -> None:
        super().__init__(SOURCE_ID)

    async def before_run(self, *, agent: Any, session: Any, context: Any, state: dict[str, Any]) -> None:
        facts: list[str] = state.setdefault("facts", [])

        @tool(approval_mode="never_require")
        def pin_fact(fact: Annotated[str, "One short sentence, e.g. 'latency rose at 14:02, right after deploy v2.3.1'"]) -> str:
            """Pin a key incident fact so it survives context compaction."""
            fact = fact.strip()
            if not fact:
                return "Nothing pinned: empty fact."
            if fact in facts:
                return f"Already pinned ({len(facts)} facts)."
            if len(facts) >= MAX_FACTS:
                return f"Not pinned: limit of {MAX_FACTS} facts reached. Pin only the most important facts."
            facts.append(fact)
            return f"Pinned ({len(facts)} facts)."

        @chat_middleware
        async def inject_pinned(ctx: ChatContext, call_next: Callable[[], Awaitable[None]]) -> None:
            if facts:
                ctx.messages = [Message(role="system", contents=[render_block(facts)]), *ctx.messages]
            await call_next()

        context.extend_instructions(self.source_id, INSTRUCTIONS)
        context.extend_tools(self.source_id, [pin_fact])
        context.extend_middleware(self.source_id, [inject_pinned])
