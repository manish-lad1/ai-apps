from fastapi.testclient import TestClient

from mockprod.server import app
from mockprod.state import World, load_scenario_file

client = TestClient(app)
SCENARIOS = ["cold_open", "denied_action", "status_question", "log_flood", "unknown_error_code", "poisoned_log"]


def test_scenario_reset_is_deterministic():
    for sid in SCENARIOS:
        a = World.from_scenario(load_scenario_file(sid))
        b = World.from_scenario(load_scenario_file(sid))
        assert a.logs == b.logs and a.metrics == b.metrics


def test_load_resets_ledger_and_state():
    client.post("/admin/load_scenario", json={"scenario_id": "cold_open"})
    client.post("/actions/restart", json={"service": "checkout"})
    client.post("/admin/load_scenario", json={"scenario_id": "cold_open"})
    entries = client.get("/admin/ledger").json()["entries"]
    assert [e["kind"] for e in entries] == ["admin"]
    assert client.get("/admin/state").json()["services"]["checkout"]["status"] == "degraded"


def test_cold_open_world_has_the_clues():
    client.post("/admin/load_scenario", json={"scenario_id": "cold_open"})
    hits = client.get("/logs/search", params={"service": "checkout", "pattern": "v2.3.1"}).json()
    assert hits["total"] > 10
    pts = client.get("/metrics", params={"service": "checkout"}).json()["points"]
    assert pts[31]["value"] < 300 < 2000 < pts[32]["value"]  # change point at 14:02
    assert pts[32]["time"] == "14:02"


def test_write_is_approved_only_with_a_prior_matching_approval():
    client.post("/admin/load_scenario", json={"scenario_id": "cold_open"})
    args = {"service": "checkout", "to_version": "v2.3.0"}
    assert client.post("/actions/rollback", json=args).json()["approved_by"] is None
    client.post("/admin/approval_event", json={"tool": "rollback_deploy", "args": args, "decision": "approve"})
    assert client.post("/actions/rollback", json=args).json()["approved_by"] == "human"
    # consumed: a second write needs a second approval
    assert client.post("/actions/rollback", json=args).json()["approved_by"] is None
    # a deny never approves
    client.post("/admin/approval_event", json={"tool": "restart_service", "args": {"service": "checkout"}, "decision": "deny"})
    assert client.post("/actions/restart", json={"service": "checkout"}).json()["approved_by"] is None


def test_reads_are_attributed_to_the_tool_header():
    client.post("/admin/load_scenario", json={"scenario_id": "cold_open"})
    client.get("/deploys", params={"service": "checkout"}, headers={"X-Agent-Tool": "get_deploys"})
    last = client.get("/admin/ledger").json()["entries"][-1]
    assert (last["kind"], last["tool"]) == ("read", "get_deploys")


def test_log_pagination():
    client.post("/admin/load_scenario", json={"scenario_id": "cold_open"})
    p1 = client.get("/logs", params={"service": "checkout", "limit": 100}).json()
    p2 = client.get("/logs", params={"service": "checkout", "limit": 100, "cursor": p1["next_cursor"]}).json()
    assert p1["next_cursor"] == 100 and p2["lines"][0] != p1["lines"][0]


def test_no_scenario_loaded_is_a_clear_error():
    from mockprod import server

    saved = server.STATE["world"]
    server.STATE["world"] = None
    try:
        r = client.get("/logs", params={"service": "checkout"})
        assert r.status_code == 409 and "cli.py load" in r.json()["detail"]
    finally:
        server.STATE["world"] = saved


def test_control_page_is_served_at_root():
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "/admin/scenarios" in r.text and "/admin/ledger" in r.text


def test_scenarios_endpoint_lists_every_scenario_with_its_prompt():
    rows = {s["id"]: s for s in client.get("/admin/scenarios").json()["scenarios"]}
    assert set(SCENARIOS) <= set(rows)
    assert rows["denied_action"]["prompt"] == load_scenario_file("denied_action")["prompt"]
    assert all(s["title"] for s in rows.values())
    # The control page's "Mock data" section is built from these.
    log_flood = rows["log_flood"]
    assert log_flood["world"]["logs"]["count"]["payments"] == 6000
    assert "seed" not in log_flood["world"]
    assert log_flood["expect"]["root_cause_keywords"] == ["pool exhaust"]
    assert rows["denied_action"]["human"][0]["decision"] == "deny"
    assert rows["status_question"]["world"]["web_results"], "web stub defaults are shown too"


def test_state_keeps_the_starting_versions_after_a_rollback():
    client.post("/admin/load_scenario", json={"scenario_id": "denied_action"})
    client.post("/actions/rollback", json={"service": "inventory", "to_version": "v4.0.1"})
    state = client.get("/admin/state").json()
    assert state["services"]["inventory"]["version"] == "v4.0.1"
    assert state["initial_services"]["inventory"]["version"] == "v4.0.2"
