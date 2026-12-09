"""S3/S4/S5: approval behaviour of create_harness_agent, verified with a scripted model."""

import asyncio
import logging

from agent_framework import (
    ChatContext,
    Content,
    Message,
    chat_middleware,
    create_harness_agent,
    create_always_approve_tool_response,
    tool,
)

from _fake import ScriptedClient, dump_request

logging.basicConfig(level=logging.ERROR)
EXECUTED: list[str] = []


@tool
def get_logs(service: str) -> str:
    """Read logs."""
    EXECUTED.append(f"get_logs({service})")
    return "ERROR pool exhausted"


@tool
def restart_unmarked(service: str) -> str:
    """Restart a service (no approval marking)."""
    EXECUTED.append(f"restart_unmarked({service})")
    return "restarted"


@tool(approval_mode="always_require")
def restart_service(service: str) -> str:
    """Restart a service (always_require)."""
    EXECUTED.append(f"restart_service({service})")
    return "restarted"


def approvals(resp):
    return [c for m in resp.messages for c in m.contents if c.type == "function_approval_request"]


def header(t):
    print(f"\n=== {t} ===")


async def case_defaults_unmarked():
    header("S3a defaults, UNMARKED write tool")
    EXECUTED.clear()
    client = ScriptedClient([[("restart_unmarked", {"service": "checkout"})], "done"])
    agent = create_harness_agent(client, tools=[get_logs, restart_unmarked], disable_web_search=True)
    s = agent.create_session()
    r = await agent.run("fix it", session=s)
    print("approval requests:", len(approvals(r)), "| executed:", EXECUTED, "| text:", r.text)


async def case_defaults_marked():
    header("S3b/S4 defaults, always_require write tool")
    EXECUTED.clear()
    client = ScriptedClient([[("restart_service", {"service": "checkout"})], "restarted, done"])
    agent = create_harness_agent(client, tools=[get_logs, restart_service], disable_web_search=True)
    s = agent.create_session()
    r = await agent.run("fix it", session=s)
    reqs = approvals(r)
    print("approval requests:", len(reqs), "| executed before approve:", EXECUTED)
    req = reqs[0]
    print("request type:", req.type, "| fn:", req.function_call.name, req.function_call.arguments, "| id:", req.id)
    r2 = await agent.run(Message(role="user", contents=[req.to_function_approval_response(approved=True)]), session=s)
    print("after approve -> executed:", EXECUTED, "| text:", r2.text)


async def case_deny_default_message():
    header("S5a deny: what does the model see?")
    EXECUTED.clear()
    client = ScriptedClient([[("restart_service", {"service": "checkout"})], "ok I won't"])
    agent = create_harness_agent(client, tools=[restart_service], disable_web_search=True)
    s = agent.create_session()
    r = await agent.run("fix it", session=s)
    req = approvals(r)[0]
    await agent.run(Message(role="user", contents=[req.to_function_approval_response(approved=False)]), session=s)
    print("executed:", EXECUTED)
    print("last request the model saw (tail):\n" + "\n".join(dump_request(client.requests[-1]).splitlines()[-3:]))


DENIAL_REDIRECT = (
    "DENIED by on-call human. Do not retry this action. Summarise your findings and call "
    "post_update to escalate to #incident-war-room."
)


@chat_middleware
async def denial_redirect(context: ChatContext, call_next):
    for m in context.messages:
        for c in m.contents:
            if c.type == "function_result" and c.result == "Error: Tool call invocation was rejected by user.":
                c.result = DENIAL_REDIRECT
    await call_next()


async def case_deny_redirect():
    header("S5b deny with chat-middleware redirect")
    EXECUTED.clear()
    client = ScriptedClient([[("restart_service", {"service": "checkout"})], "escalating"])
    agent = create_harness_agent(
        client, tools=[restart_service], disable_web_search=True, middleware=[denial_redirect]
    )
    s = agent.create_session()
    r = await agent.run("fix it", session=s)
    req = approvals(r)[0]
    await agent.run(Message(role="user", contents=[req.to_function_approval_response(approved=False)]), session=s)
    print("last request the model saw (tail):\n" + "\n".join(dump_request(client.requests[-1]).splitlines()[-2:]))


async def case_allowlist_rules():
    header("S3c auto_approval_rules allowlist (all tools always_require, reads allowlisted)")
    EXECUTED.clear()
    read = tool(get_logs.func, approval_mode="always_require") if hasattr(get_logs, "func") else None

    @tool(approval_mode="always_require")
    def get_logs_req(service: str) -> str:
        """Read logs (marked)."""
        EXECUTED.append("get_logs_req")
        return "logs"

    allow = {"get_logs_req"}
    client = ScriptedClient(
        [[("get_logs_req", {"service": "checkout"})], [("restart_service", {"service": "checkout"})], "x"]
    )
    agent = create_harness_agent(
        client,
        tools=[get_logs_req, restart_service],
        disable_web_search=True,
        auto_approval_rules=[lambda fc: fc.name in allow],
    )
    s = agent.create_session()
    r = await agent.run("fix it", session=s)
    print("executed:", EXECUTED, "| pending approvals:", [a.function_call.name for a in approvals(r)])


async def case_disable_auto_approval():
    header("S3d disable_tool_auto_approval=True with always_require tool")
    EXECUTED.clear()
    client = ScriptedClient([[("restart_service", {"service": "checkout"})], "x"])
    agent = create_harness_agent(
        client,
        tools=[restart_service],
        disable_web_search=True,
        disable_tool_auto_approval=True,
        auto_approval_rules=[lambda fc: True],  # ignored when middleware disabled?
    )
    s = agent.create_session()
    r = await agent.run("fix it", session=s)
    print("executed:", EXECUTED, "| pending approvals:", [a.function_call.name for a in approvals(r)])
    r = await agent.run("fix it", session=None) if False else None


async def case_standing_rule():
    header("S3e 'don't ask again' standing approval: same session vs new session")
    EXECUTED.clear()
    client = ScriptedClient(
        [
            [("restart_service", {"service": "checkout"})], "1",
            [("restart_service", {"service": "payments"})], "2",
            [("restart_service", {"service": "auth"})], "3",
        ]
    )
    agent = create_harness_agent(client, tools=[restart_service], disable_web_search=True)
    s = agent.create_session()
    r = await agent.run("a", session=s)
    req = approvals(r)[0]
    await agent.run(Message(role="user", contents=[create_always_approve_tool_response(req)]), session=s)
    r = await agent.run("b", session=s)
    print("same session second call -> approvals:", len(approvals(r)), "| executed:", EXECUTED)
    s2 = agent.create_session()
    r = await agent.run("c", session=s2)
    print("new session -> approvals:", len(approvals(r)))
    print("session state keys:", list(s.state.keys()))


async def main():
    for c in [
        case_defaults_unmarked,
        case_defaults_marked,
        case_deny_default_message,
        case_deny_redirect,
        case_allowlist_rules,
        case_disable_auto_approval,
        case_standing_rule,
    ]:
        try:
            await c()
        except Exception as e:  # noqa: BLE001
            print("EXCEPTION:", type(e).__name__, e)


asyncio.run(main())
