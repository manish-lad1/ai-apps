import os
import socket
import threading
import time

import httpx
import pytest
import uvicorn


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="session")
def mockprod_url():
    """Real mock prod over HTTP (tools call it with httpx), on a free port, for the whole session."""
    from mockprod.server import app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(f"{url}/admin/ledger")
            break
        except httpx.ConnectError:
            time.sleep(0.05)
    os.environ["MOCKPROD_URL"] = url
    os.environ["LLM_PROVIDER"] = "ollama"
    from agent.config import get_settings

    get_settings.cache_clear()
    yield url
    server.should_exit = True


@pytest.fixture(autouse=True)
def _isolate_file_memory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # harness file memory writes ./agent-file-memory
