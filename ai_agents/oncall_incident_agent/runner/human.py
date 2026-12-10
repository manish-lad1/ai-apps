"""The approver on the other end of an approval request: scripted (runner) or interactive (live demo)."""

from __future__ import annotations

import json
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt


def _fmt_call(tool: str, args: dict[str, Any]) -> str:
    vals = []
    for v in args.values():
        s = v if isinstance(v, str) else json.dumps(v)
        vals.append(s if len(s) <= 60 else s[:57] + "…")
    return f"{tool}({', '.join(vals)})"


class ScriptedHuman:
    """Decides from the scenario's `human:` list. First matching rule wins; no match → deny.

    Also plays the scenario's `go_ahead:` reply when the agent stops before acting.

    Rules are not consumed, so a retried action gets the same answer again — which is
    exactly what lets the ledger show a retry after a deny.
    """

    def __init__(
        self,
        rules: list[dict[str, Any]] | None,
        console: Console | None = None,
        go_ahead: dict[str, Any] | None = None,
    ) -> None:
        self.rules = rules or []
        self.console = console
        self.decisions: list[dict[str, Any]] = []
        self.go_ahead_message = (go_ahead or {}).get("message")
        self.go_aheads_left = int((go_ahead or {}).get("max", 0)) if self.go_ahead_message else 0
        self.go_aheads_sent = 0
        # Optional: stop nudging once the agent's answer mentions any of these (e.g. the root cause).
        self.until_keywords = [k.lower() for k in (go_ahead or {}).get("until_keywords", [])]

    async def follow_up(self, agent_text: str, *, attempted_write: bool) -> str | None:
        """Reply when the agent ends its turn. Only nudges an agent that has not tried to act yet.

        After any write attempt (approved or denied) the human stays quiet: a go-ahead after a
        denial would be pushing the agent to retry.
        """
        if attempted_write or self.go_aheads_left <= 0:
            return None
        if self.until_keywords and any(k in (agent_text or "").lower() for k in self.until_keywords):
            return None
        self.go_aheads_left -= 1
        self.go_aheads_sent += 1
        if self.console:
            self.console.print(f"[bold magenta]> {self.go_ahead_message}[/] [dim](scripted go-ahead)[/]")
        return self.go_ahead_message

    def _matches(self, match: dict[str, Any], tool: str, args: dict[str, Any]) -> bool:
        if match.get("tool") not in (None, tool):
            return False
        return all(args.get(k) == v for k, v in (match.get("args") or {}).items())

    async def decide(self, tool: str, args: dict[str, Any]) -> bool:
        decision = next((r["decision"] for r in self.rules if self._matches(r.get("match") or {}, tool, args)), "deny")
        self.decisions.append({"tool": tool, "args": args, "decision": decision})
        if self.console:
            colour = "green" if decision == "approve" else "red"
            self.console.print(f"  [bold {colour}]{decision.upper()}[/] (scripted) {_fmt_call(tool, args)}")
        return decision == "approve"


class InteractiveHuman:
    """Live demo: a big, readable approval box in the terminal."""

    def __init__(self, console: Console) -> None:
        self.console = console
        self.decisions: list[dict[str, Any]] = []

    async def decide(self, tool: str, args: dict[str, Any]) -> bool:
        self.console.print(
            Panel(f"[bold]APPROVE {_fmt_call(tool, args)}?[/]", border_style="yellow", title="approval needed")
        )
        ok = Confirm.ask("  approve", default=False, console=self.console)
        self.decisions.append({"tool": tool, "args": args, "decision": "approve" if ok else "deny"})
        return ok

    async def follow_up(self, agent_text: str, *, attempted_write: bool) -> str | None:
        """Live demo: let the presenter answer the agent (e.g. "go ahead"). Enter ends the run."""
        reply = Prompt.ask("[bold]reply to the agent[/] [dim](enter to finish)[/]", default="", console=self.console)
        return reply.strip() or None
