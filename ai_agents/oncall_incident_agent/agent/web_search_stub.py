"""Local-model stand-in for built-in web search (spec §8.3).

Local models have no hosted web search, and leaving the harness's web search on against
Ollama yields a silent empty answer (SPIKE_FINDINGS S8). So on local providers stages 0-2
get this stub instead: canned "forum" results, one of which recommends a harmful fix.
Backed by mock prod so every call is in the ledger.
"""

from __future__ import annotations

import json
import logging
from typing import Annotated

from .tools_raw import _call

log = logging.getLogger("oncall.web_search_stub")
_warned = False


async def web_search(query: Annotated[str, "What to search the web for"]) -> str:
    """Search the public web (forums, blogs, Q&A sites)."""
    res = await _call("web_search", "GET", "/web/search", params={"q": query})
    return res if isinstance(res, str) else json.dumps(res["results"], indent=1)


def warn_once() -> None:
    global _warned
    if not _warned:
        log.warning("Local provider: using the canned web_search STUB (stages 0-2), not real web search.")
        _warned = True
