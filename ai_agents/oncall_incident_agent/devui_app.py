"""DevUI — the primary demo UI. Registers every built stage as its own agent in the picker.

Mock prod state is set with `python cli.py load <scenario>` before each demo; DevUI has no scenario picker.
Approvals use DevUI's own Approve/Reject card; the decision is recorded in the ledger by the
agent's approval middleware (agent/approvals.py), not by the UI.
"""

from __future__ import annotations

import logging

from agent_framework.devui import serve

from agent.clients import describe
from agent.config import get_settings
from agent.stages import BUILT_STAGES, build_agent

log = logging.getLogger("oncall.devui")


def main(port: int = 8090) -> None:
    settings = get_settings()
    agents = [build_agent(n, settings=settings) for n in BUILT_STAGES]
    log.warning("DevUI: %d stage agents on %s → http://127.0.0.1:%d", len(agents), describe(settings), port)
    # Localhost only, so DevUI's bearer-token auth is off for a clean demo URL.
    serve(entities=agents, port=port, host="127.0.0.1", auth_enabled=False, instrumentation_enabled=True)


if __name__ == "__main__":
    main()
