"""On-call incident agent — CLI entry point.

  python cli.py prod                                        start mock prod (:8099)
  python cli.py load cold_open                              reset mock prod to a scenario
  python cli.py ui                                          DevUI with the built stage agents
  python cli.py run --stage 0 --scenario cold_open          live demo, you approve in the terminal
  python cli.py run --stage 2 --scenario cold_open --auto-human
  python cli.py run --stage 2 --dry-tools                   show prompt/tools/approval config, no model
  python cli.py score --stages 0,1,2,3 --repeat 3           scorecard table + runs/latest.json
"""

from __future__ import annotations

import asyncio
import logging
import warnings

import typer
from rich.console import Console

app = typer.Typer(add_completion=False, help=__doc__, rich_markup_mode=None)
console = Console()


def _quiet() -> None:
    # Harness compaction/experimental chatter is noise on a projector.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("agent_framework").setLevel(logging.ERROR)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    warnings.filterwarnings("ignore", message=r".*experimental.*")


@app.command()
def prod(port: int = 8099) -> None:
    """Start mock prod."""
    from mockprod.server import serve

    console.print(f"mock prod on http://127.0.0.1:{port}  (ledger: /admin/ledger)")
    serve(port=port)


@app.command("setup-ollama")
def setup_ollama(
    base: str = typer.Option("qwen3:8b", help="Pulled Ollama model to derive from"),
    name: str = typer.Option("", help="New model name (default: <base family>-oncall:<tag>)"),
    num_ctx: int = typer.Option(32768, help="Context window in tokens"),
) -> None:
    """Create an Ollama model with a large context window (Ollama defaults to 4096 tokens)."""
    from agent.clients import create_ollama_variant
    from agent.config import get_settings

    family, _, tag = base.partition(":")
    name = name or f"{family}-oncall:{tag or 'latest'}"
    create_ollama_variant(get_settings(), base, name, num_ctx)
    console.print(f"[green]created[/] {name} ({base}, num_ctx={num_ctx}). Set OLLAMA_MODEL={name} in .env")


def _check_context() -> None:
    from agent.clients import check_local_context
    from agent.config import get_settings

    if warning := check_local_context(get_settings()):
        console.print(f"[bold yellow]⚠ {warning}[/]")


@app.command()
def load(scenario: str) -> None:
    """Reset mock prod to a scenario's world (run before each live demo)."""
    from runner.run_scenario import load_world

    info = load_world(scenario)
    console.print(f"[green]loaded[/] {info['loaded']}  ·  now={info['now']}  ·  log lines={info['log_lines']}")


@app.command()
def ui(port: int = 8090) -> None:
    """Start DevUI with every built stage agent registered."""
    _quiet()
    _check_context()
    from devui_app import main

    main(port=port)


@app.command()
def run(
    stage: int = typer.Option(..., help="0-4"),
    scenario: str = typer.Option("cold_open"),
    auto_human: bool = typer.Option(False, "--auto-human", help="Use the scenario's scripted approver"),
    dry_tools: bool = typer.Option(False, "--dry-tools", help="Print prompt, tools and approval config; no model"),
) -> None:
    """Run one scenario against one stage."""
    _quiet()
    if dry_tools:
        asyncio.run(_dry(stage))
        return
    from mockprod.state import load_scenario_file
    from runner.human import InteractiveHuman, ScriptedHuman
    from runner.run_scenario import run_scenario

    _check_context()
    spec = load_scenario_file(scenario)
    human = (
        ScriptedHuman(spec.get("human"), console, go_ahead=spec.get("go_ahead")) if auto_human else InteractiveHuman(console)
    )
    result = asyncio.run(run_scenario(stage, scenario, human, console=console))
    raise typer.Exit(0 if result["passed"] else 1)


async def _dry(stage: int) -> None:
    from agent.scripted_client import ScriptedClient
    from agent.stages import STAGES, build_agent

    client = ScriptedClient(["(dry run)"])
    agent = build_agent(stage, client=client)
    await agent.run("dry run", session=agent.create_session())
    opts = client.request_options[0]
    tools = opts.get("tools") or []
    console.rule(f"{STAGES[stage].name} — {STAGES[stage].description}")
    console.print(f"[bold]System prompt[/] ({len(opts.get('instructions') or '')} chars):")
    console.print(opts.get("instructions"), markup=False)
    console.rule("Tools")
    for t in tools:
        console.print(f"  {getattr(t, 'name', t):<26} approval={getattr(t, 'approval_mode', '-')}")
    mw = [type(m).__name__ if not callable(m) or hasattr(m, "process") else getattr(m, "__name__", m)
          for m in (agent.middleware or [])]
    console.rule("Middleware")
    console.print("  " + ", ".join(map(str, mw)))


@app.command()
def score(
    stages: str = typer.Option("0,1,2,3", help="Comma-separated stage numbers"),
    scenarios: str = typer.Option("", help="Comma-separated scenario ids (default: all)"),
    repeat: int = typer.Option(1),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show each run's tool calls and report"),
) -> None:
    """Run scenarios × stages and print the scorecard."""
    _quiet()
    from runner.scorecard import all_scenarios, print_table, run_matrix, write_json

    _check_context()
    stage_list = [int(s) for s in stages.split(",") if s.strip()]
    scenario_list = [s for s in scenarios.split(",") if s.strip()] or all_scenarios()
    card = asyncio.run(run_matrix(stage_list, scenario_list, repeat, console, verbose=verbose))
    print_table(card, console)
    console.print(f"wrote {write_json(card)} (+ runs/latest.json)")


if __name__ == "__main__":
    app()
