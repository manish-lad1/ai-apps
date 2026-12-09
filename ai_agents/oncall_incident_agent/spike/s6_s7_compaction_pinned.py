"""S6/S7: force compaction with a small window; check a pinned-facts block survives it."""

import asyncio
import logging

from agent_framework import (
    ChatContext,
    ContextProvider,
    Message,
    chat_middleware,
    create_harness_agent,
    tool,
)

from _fake import ScriptedClient

logging.basicConfig(level=logging.WARNING)

BIG = "\n".join(f"2026-12-12T14:{i % 60:02d}:00 INFO checkout request ok id={i} latency=12ms" for i in range(400))


@tool
def get_logs(service: str) -> str:
    """Return raw logs."""
    return BIG


class PinnedFacts(ContextProvider):
    def __init__(self):
        super().__init__("pinned_facts")

    async def before_run(self, *, agent, session, context, state):
        facts = state.setdefault("facts", [])

        @tool(approval_mode="never_require")
        def pin_fact(fact: str) -> str:
            """Pin a key incident fact so it survives context compaction."""
            facts.append(fact)
            return f"pinned ({len(facts)} facts)"

        @chat_middleware
        async def inject(ctx: ChatContext, call_next):
            if facts:
                block = "## Incident facts (pinned)\n" + "\n".join(f"- {f}" for f in facts)
                ctx.messages = [Message(role="system", contents=[block]), *ctx.messages]
            await call_next()

        context.extend_tools(self.source_id, [pin_fact])
        context.extend_middleware(self.source_id, [inject])


def summarize(i, msgs):
    chars = sum(len(str(c.text or c.result or c.arguments or "")) for m in msgs for c in m.contents)
    pinned = any("Incident facts (pinned)" in (c.text or "") for m in msgs for c in m.contents)
    results = sum(1 for m in msgs for c in m.contents if c.type == "function_result")
    return f"req {i:2d}: msgs={len(msgs):3d} chars={chars:7d} tool_results={results:2d} pinned_block={pinned}"


async def run(window):
    script = [[("pin_fact", {"fact": "started 14:02 after deploy checkout v2.3.1"})]]
    script += [[("get_logs", {"service": "checkout"})] for _ in range(8)]
    script += ["final report"]
    client = ScriptedClient(script)
    agent = create_harness_agent(
        client,
        tools=[get_logs],
        disable_web_search=True,
        max_context_window_tokens=window,
        max_output_tokens=1000 if window else None,
        context_providers=[PinnedFacts()],
    )
    s = agent.create_session()
    await agent.run("investigate", session=s)
    print(f"\n--- max_context_window_tokens={window} ---")
    for i, msgs in enumerate(client.requests):
        print(summarize(i, msgs))
    # second turn: is the fact still there (after-run compaction + new run)?
    client.script = ["turn2 done"]
    await agent.run("what did you pin?", session=s)
    print(summarize(len(client.requests) - 1, client.requests[-1]), "(turn 2)")


async def main():
    await run(None)
    await run(8000)


asyncio.run(main())
