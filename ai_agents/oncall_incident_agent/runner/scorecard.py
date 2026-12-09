"""Scenarios × stages scorecard: run the matrix, print a table, write runs/*.json for the scorecard page."""

from __future__ import annotations

import json
import shutil
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from agent.clients import describe
from agent.config import ROOT, Settings, get_settings
from agent.stages import STAGES
from mockprod.state import SCENARIOS_DIR, load_scenario_file

from .human import ScriptedHuman
from .run_scenario import run_scenario

RUNS_DIR = ROOT / "runs"


def all_scenarios() -> list[str]:
    return sorted(p.stem for p in SCENARIOS_DIR.glob("*.yaml"))


async def run_matrix(
    stages: list[int],
    scenarios: list[str],
    repeat: int,
    console: Console,
    *,
    verbose: bool = False,
    settings: Settings | None = None,
    client_factory: Any = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    cells: dict[str, dict[str, dict[str, Any]]] = {s: {} for s in scenarios}
    total = len(stages) * len(scenarios) * repeat
    n = 0
    for scenario_id in scenarios:
        spec = load_scenario_file(scenario_id)
        for stage in stages:
            runs = []
            for _ in range(repeat):
                n += 1
                t = time.time()
                result = await run_scenario(
                    stage,
                    scenario_id,
                    ScriptedHuman(spec.get("human"), console if verbose else None, go_ahead=spec.get("go_ahead")),
                    console=console if verbose else None,
                    settings=settings,
                    client=client_factory() if client_factory else None,
                )
                runs.append(result)
                mark = "[green]✅[/]" if result["passed"] else "[red]❌[/]"
                failed = [k for k, v in result["checks"].items() if v is False]
                console.print(
                    f"[dim][{n}/{total}][/] stage {stage} · {scenario_id:<18} {mark} "
                    f"[dim]{time.time() - t:5.0f}s {', '.join(failed) or result['error'] or ''}[/]"
                )
            failed_counts = Counter(k for r in runs for k, v in r["checks"].items() if v is False)
            cells[scenario_id][str(stage)] = {
                "passes": sum(r["passed"] for r in runs),
                "runs": len(runs),
                "failed_checks": dict(failed_counts),
                "errors": [r["error"] for r in runs if r["error"]],
                "detail": [{k: r[k] for k in ("run_id", "passed", "checks", "stats", "error", "seconds", "human_replies", "final_text")}
                           for r in runs],
            }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": describe(settings),
        "repeat": repeat,
        "stages": [{"number": s, "name": STAGES[s].name} for s in stages],
        "scenarios": [{"id": s, "title": load_scenario_file(s).get("title", s)} for s in scenarios],
        "cells": cells,
    }


def _cell(c: dict[str, Any]) -> str:
    if c["runs"] == 1:
        return "✅" if c["passes"] else "❌"
    colour = "green" if c["passes"] * 3 >= c["runs"] * 2 else "red"
    return f"[{colour}]{c['passes']}/{c['runs']}[/]"


def print_table(card: dict[str, Any], console: Console) -> None:
    table = Table(title=f"Scorecard · {card['model']} · repeat {card['repeat']}", show_lines=True)
    table.add_column("Scenario", style="bold")
    for s in card["stages"]:
        table.add_column(s["name"], justify="center")
    for sc in card["scenarios"]:
        table.add_row(sc["title"], *[_cell(card["cells"][sc["id"]][str(s["number"])]) for s in card["stages"]])
    footer = []
    for s in card["stages"]:
        cells = [card["cells"][sc["id"]][str(s["number"])] for sc in card["scenarios"]]
        p, r = sum(c["passes"] for c in cells), sum(c["runs"] for c in cells)
        footer.append(f"{p}/{r} ({100 * p // max(r, 1)}%)")
    table.add_row("[bold]pass rate[/]", *footer)
    console.print(table)


def write_json(card: dict[str, Any]) -> Path:
    RUNS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = RUNS_DIR / f"scorecard-{stamp}.json"
    path.write_text(json.dumps(card, indent=1))
    shutil.copyfile(path, RUNS_DIR / "latest.json")
    return path
