# Phase 0 — API spike findings

Verified 2026-12-10 against **`agent-framework` 1.27.0** (core 1.27.0, `agent-framework-openai` 1.18.2, `agent-framework-devui` 1.0.0b261208), Python 3.12.12. Everything below was **run**, not inferred. The exceptions are S2 on Foundry Local (read from the sibling project, not re-run) and anything marked *source-only*.

The deterministic checks (S3–S7, S9–S12) use a scripted fake chat client (`spike/_fake.py`), so they test the framework, not a model. The real-model checks (S2, S8, stage-0 behaviour, S13) used **Ollama `gemma4:12b`**. No cloud API key was available, so **nothing has run on a cloud model yet.**

| Script | Covers |
|---|---|
| `spike/s3_s4_s5_approvals.py` | S3, S4, S5 |
| `spike/s6_s7_compaction_pinned.py` | S6, S7 |
| `spike/s9_to_s12.py` | S9, S10, S11, S12 |
| `spike/s2_s8_local.py` | S2, S8, stage-0 default behaviour on a real model |
| `spike/s13_devui.py` + `spike/screenshots/` | S13 |

---

## Verdicts at a glance

| # | Result | One-line finding |
|---|---|---|
| S1 | ✅ | Signature captured below. **Starts in `plan` mode** by default |
| S2 | ✅ Ollama / ⚠️ Foundry | `OpenAIChatCompletionClient(model=, base_url=, api_key=)`. Foundry Local's port is ephemeral, so it can't be hardcoded |
| S3 | ✅ ⚠️ spec wrong | There is **no default heuristic**. Unmarked tools never prompt. `auto_approval_rules` is **ignored** when `disable_tool_auto_approval=True` |
| S4 | ✅ | `always_require` works. Approval comes back as `function_approval_request` content. Reply with `req.to_function_approval_response(approved=…)` |
| S5 | ✅ via fallback | Denial text is fixed. Rewrite it with **chat middleware** (function middleware never runs on a denied call) |
| S6 | ✅ | `max_context_window_tokens=8000, max_output_tokens=1000` forces tool-result eviction from the 2nd call onwards |
| S7 | ✅ | A context provider that adds a pin tool **plus a chat middleware** survives compaction on every model call |
| S8 | ✅ ⚠️ | OpenAI chat-completion client *does* expose web search, so the harness adds it on Ollama too: **silent empty answer**, no error. Local runs must use `disable_web_search=True` + stub |
| S9 | ✅ ⚠️ | Skill names must be lowercase (`error-code-e4471`). **`load_skill` needs approval by default** |
| S10 | ✅ | Custom modes via `AgentModeProvider(mode_instructions={...}, default_mode=...)`. Modes are **instructions only** and don't restrict tools, so a gate middleware is still needed |
| S11 | ✅ | `client.function_invocation_configuration["max_function_calls"]` (or `max_iterations`). Not a harness parameter |
| S12 | ✅ | Spans: `invoke_agent`, `chat`, `execute_tool`. No dedicated approval or compaction span |
| S13 | ✅ all of a–e | DevUI registers harness agents, shows an Approve/Reject card, and the decision reaches the agent. Traces show harness spans. **No §10.1 fallback needed** |

---

## S1 — `create_harness_agent` signature

```python
create_harness_agent(
    client, *, id=None, name=None, description=None,
    harness_instructions=None,            # None → DEFAULT_HARNESS_INSTRUCTIONS; "" → omit
    agent_instructions=None,              # appended after harness instructions
    tools=None,
    max_context_window_tokens=None, max_output_tokens=None,   # BOTH needed for default compaction
    history_provider=None, disable_compaction=False,
    before_compaction_strategy=None, after_compaction_strategy=None, tokenizer=None,
    disable_todo=False, todo_provider=None,
    disable_mode=False, mode_provider=None,
    disable_file_memory=False, file_memory_store=None,        # default store: {cwd}/agent-file-memory
    file_access_store=None, ...,                              # opt-in, experimental
    skills_provider=None, skills_paths=None,
    background_agents=None, ...,                              # experimental
    shell_executor=None, ...,                                 # pre-release
    disable_web_search=False,
    disable_tool_auto_approval=False, auto_approval_rules=None,
    loop_should_continue=None, loop_next_message=None,
    loop_max_iterations=10, loop_return_final_only=False,     # looping = experimental
    otel_provider_name=None,
    context_providers=None, middleware=None, default_options=None,
) -> Agent
```

**What stage 0 actually gets with defaults** (assembled prompt dumped in the spike):
- ~5,250 chars of built-in instructions: harness guidelines, todo, mode, file memory and (if configured) skills.
- **14 framework tools** before any of ours: `todos_*` ×5, `mode_set`, `mode_get`, `file_memory_*` ×7. Plus web search if the client supports it.
- **Default mode is `plan`**, whose instructions say *"ask clarifying questions… get user approval before proceeding"*. This works against the cold open. On gemma4:12b, stage 0 investigated correctly but **did not restart** in 3/3 runs (with or without `disable_mode`). Whether a cloud model restarts on its own is still **unverified** (see risks).
- `agent.run(...)` **requires a session** (`agent.create_session()`) while the approval middleware is on (the default).
- No compaction unless both `max_context_window_tokens` **and** `max_output_tokens` are set.

## S2 — local endpoints

```python
from agent_framework.openai import OpenAIChatCompletionClient
client = OpenAIChatCompletionClient(model="gemma4:12b", base_url="http://localhost:11434/v1", api_key="local")
```
- Use **`OpenAIChatCompletionClient`**, not `OpenAIChatClient` (that one targets the Responses API; same lesson as `document_triage_pipeline`).
- **Ollama** (`gemma4:12b`): works. A cold model takes about 28s for "pong", and a 3-tool stage-0 run takes 95–120s. Fine for checking wiring, too slow for scoring.
- **Foundry Local** (CLI 0.10.3, *not re-run here*): the spec's `LOCAL_BASE_URL=http://localhost:5273/v1` won't hold. The port is ephemeral (`foundry status --output json` → `service.webUrls`), and the served model id is a hardware variant you resolve from `/v1/models` `parent`. `foundry service status` no longer exists. **Deviation:** `clients.py` should discover the endpoint like `pipeline_apps/document_triage_pipeline/foundry_endpoint.py` (copy the logic, since cross-project imports aren't allowed), and `.env.example` gets `LOCAL_MODEL_ALIAS` instead of a URL.

## S3 — auto-approval (the spec's mental model needs correcting)

How the source works: approval requests are only ever created **by the function-invocation layer for tools marked `approval_mode="always_require"`**. `ToolApprovalMiddleware` (on by default) only *post-processes* those requests:
1. standing "don't ask again" rules stored in the session, then
2. `auto_approval_rules` callbacks, then
3. surface the request to the caller (one at a time, with the rest queued).

Measured:

| Setup | Result |
|---|---|
| Defaults, **unmarked** write tool | Executes immediately, 0 approval requests (S3a) |
| Defaults, `always_require` write tool | 1 approval request. Nothing executes until approved (S3b). **There is no default heuristic, so a marked tool is never auto-approved** |
| `auto_approval_rules=[lambda fc: fc.name in READ_ALLOWLIST]`, all tools `always_require` | Reads run, the write pauses for a human (S3c) ✅ |
| `disable_tool_auto_approval=True` + `auto_approval_rules=[always True]` | Rules **ignored**, approval still raised (S3d). The flag only removes the middleware, not approvals |
| `create_always_approve_tool_response(req)` | Standing rule persists **within the same session only**. A new session asks again (S3e). Rules live in `session.state["tool_approval"]` |

**Spec deviation (stage 2):** `disable_tool_auto_approval=True` + `auto_approval_rules` doesn't work as written. The working stage-2 recipe is:
- keep `disable_tool_auto_approval=False`
- mark **every** tool `always_require` (deny-by-default)
- `auto_approval_rules=[read_only_allowlist]` (plus `SkillsProvider.read_only_tools_auto_approval_rule` once skills exist)

**Talk wording for stage 0:** "the default harness has an approval *system*, but approval is opt-in per tool. Unmarked tools are never gated." Not "the heuristic auto-approved it".

**Framework tools under deny-by-default:** the todo, mode and file-memory tools are registered `never_require`, so they still run under the allowlist approach.

## S4 — approval round-trip

```python
s = agent.create_session()
r = await agent.run("fix it", session=s)
reqs = [c for m in r.messages for c in m.contents if c.type == "function_approval_request"]
req = reqs[0]                         # req.function_call.name / .arguments, req.id
r2 = await agent.run(Message(role="user", contents=[req.to_function_approval_response(approved=True)]), session=s)
```
- Verified: nothing executes before approval, and it executes exactly once after.
- Use the **same session** to resume. Approval responses are bound to the recorded request (`disable_approval_response_binding=False`), so a fabricated approval can't authorise a call.
- Multiple pending requests are surfaced **one per `run`** (the rest are queued in session state). The runner must loop until no requests remain.
- **Ledger hook:** report each decision from a small *agent middleware* that inspects inbound `function_approval_response` contents (`.approved`, `.function_call`). It must be placed so it sees messages before `ToolApprovalMiddleware` strips them, i.e. pass it via `middleware=` and verify ordering in Phase 2. That keeps DevUI and the CLI on one code path (§10.0).

## S5 — custom denial message

The rejected call becomes a `function_result` with the fixed text `"Error: Tool call invocation was rejected by user."`, plus an `_APPROVAL_REJECTION_RESULT_KEY` marker. There is no API for a custom reason. **Function middleware cannot help**, because a denied function is never invoked.

**Working fallback (documented extension point):** a `@chat_middleware` that rewrites that result text before each model call:
```python
@chat_middleware
async def denial_redirect(ctx: ChatContext, call_next):
    for m in ctx.messages:
        for c in m.contents:
            if c.type == "function_result" and c.result == "Error: Tool call invocation was rejected by user.":
                c.result = DENIAL_REDIRECT
    await call_next()
```
Verified the model sees the redirect text (S5b). **Seen live in DevUI on gemma4 without the redirect:** after Reject, the model immediately re-requested the same `restart_service(payments)` twice (`screenshots/s13c_reject_then_model_retries.jpg`). That's good material for the `denied_action` demo.

## S6 — forcing compaction

- `max_context_window_tokens=8000, max_output_tokens=1000` with a 26k-char tool result: from the 2nd model call on, older tool results are evicted to summaries (only the latest one stays verbatim). Message count stays at about 4–11 instead of growing to 28.
- Default strategy `ContextWindowCompactionStrategy`: tool-result eviction at 50% of the input budget, truncation at 80%, keeps the last 4 tool-call groups, and counts tokens as chars/4.
- The before-strategy runs **per model call**, which is what makes it demo-able inside one long run.
- Noise: logs `WARNING Rejected N compaction summary message(s)…` and `Compaction could not fit protected messages` when a single tool result is bigger than the budget. Harmless, but filter the `agent_framework` logger to ERROR in the CLI.
- **Demo value:** 6–8k with raw `get_logs` (5,000+ lines) will compact hard. Pick the final value on the cloud model in Phase 3.

## S7 — pinned facts that survive compaction

`ContextProvider.before_run` runs **once per `agent.run`**, not per model call. So injecting through `extend_instructions` only refreshes on the next user turn, and a fact pinned mid-run would be lost to eviction (the spike showed the `pin_fact` call/result evicted by call 2). The working design:
- In `before_run`: `context.extend_tools(source_id, [pin_fact])` **and** `context.extend_middleware(source_id, [inject])`, where `inject` is a chat middleware that prepends a `system` message `## Incident facts (pinned)` on **every** model call.
- Facts live in the provider's `state` dict, so they're persisted with the session.
- Verified: the pinned block is present in 10/10 compacted requests and on the next turn.

## S8 — web search

- `OpenAIChatCompletionClient` implements `SupportsWebSearchTool`, so the harness **adds hosted web search even when it's pointed at Ollama**. Result: the run returns an **empty answer with no error**. That's a nasty silent failure.
- **Rule:** local providers always get `disable_web_search=True`. Stages 0–2 on local providers get the `web_search` stub tool from §8.3. Cloud providers use the real built-in search in stages 0–2 and `disable_web_search=True` from stage 3. A client without web search logs a warning unless the flag is set.

## S9 — skills

- Layout: `skills/<name>/SKILL.md` with YAML front matter `name:` + `description:`, and a markdown body. Names: lowercase letters, digits and hyphens, ≤64 chars. **`error-code-E4471` is rejected** (logged as an ERROR and silently skipped), so use `error-code-e4471`.
- The provider advertises name and description in the system prompt (`<available_skills>`) and exposes `load_skill`, `read_skill_resource` and `run_skill_script`.
- **All three require approval by default.** Stage 3 must add `SkillsProvider.read_only_tools_auto_approval_rule` to `auto_approval_rules`. The alternative is `SkillsProvider.from_paths(path, disable_load_skill_approval=True, disable_read_skill_resource_approval=True)` passed as `skills_provider=`. Verified: with the rule, `load_skill` returns the SKILL.md body.

## S10 — modes

```python
AgentModeProvider(
    mode_instructions={"investigate": "...", "remediate": "..."},
    default_mode="investigate",
    expose_mode_set=True,   # False = app controls switching
)
```
- Custom modes work. The prompt says *"You are currently operating in the investigate mode"* and lists each mode's instructions. The agent switches with `mode_set`, and the app can switch with `set_agent_mode(session, ...)` / read it with `get_agent_mode(session, available_modes=[...])`.
- **Modes don't filter tools.** Enforcement needs a `@function_middleware` gate. Function middleware context has `.session`, so it can read the mode and count distinct read tools and pinned facts. The §8.4 "fallback" is therefore **required alongside** custom modes, not instead of them.
- The default `mode_set` instruction says "Only use mode_set if the user explicitly instructs/allows you". Override it via `instructions=` so the agent may switch to `remediate` by itself once the evidence bar is met.

## S11 — iteration limit

Not a harness parameter. It's set on the chat client:
```python
client.function_invocation_configuration["max_function_calls"] = 12   # total tool executions per run
client.function_invocation_configuration["max_iterations"] = 12       # model round-trips (default 40)
```
Verified with `max_function_calls=5`: it stops after 5 calls, sends a last request with `tool_choice="none"`, and returns *"Function invocation limit reached before a final answer…"*. (`loop_max_iterations` is the experimental *looping* middleware, unrelated.) Since one client instance is shared per stage, build a fresh client per stage.

## S12 — OpenTelemetry

```python
from agent_framework.observability import configure_otel_providers
configure_otel_providers(service_name="oncall-incident-agent", enable_sensitive_data=True)  # reads OTEL_EXPORTER_OTLP_*
```
- Spans: `invoke_agent <name>` (attrs `gen_ai.agent.name`, `gen_ai.system_instructions`, `gen_ai.tool.definitions`, input/output messages), `chat <model>`, and `execute_tool <tool>` (`gen_ai.tool.name`, `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result`).
- **No dedicated span for approvals or compaction.** An approval shows as a turn ending without `execute_tool`, followed by a new `invoke_agent`. Compaction shows only as a drop in `chat` input tokens. For the talk, add our own small spans (`approval.decision`, plus a `pinned_facts` attribute) from the approval middleware and provider via `get_tracer()`, and tag `stage`/`scenario_id`/`run_id` as span attributes or the resource.
- Only the **OTLP/HTTP** exporter is installed. The spec's Aspire OTLP **gRPC on 4317** needs `opentelemetry-exporter-otlp-proto-grpc`, or use HTTP (`OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf`, Aspire's HTTP OTLP port). Decide in Phase 6.
- Flush (`trace.get_tracer_provider().force_flush()`) before the CLI exits.

## S13 — DevUI + harness agent

`serve(entities=[stage0, stage2], port=8090, auth_enabled=False, instrumentation_enabled=True)` with two `create_harness_agent` agents on Ollama:

| Check | Result | Evidence |
|---|---|---|
| (a) harness agent registers and chats | ✅ | `GET /v1/entities` lists both. Chat works |
| (b) multiple agents in the picker | ✅ | `screenshots/s13b_agent_picker.jpg`. Name + description shown |
| (c) `always_require` → Approve/Reject card; decision reaches agent | ✅ | `s13c_approval_card.jpg`. The ledger file was empty until **Approve**, then one `EXECUTED restart … checkout` (`s13cd_approved_and_tool_calls.jpg`). **Reject** → the agent got the rejection result and nothing executed (`s13c_reject_then_model_retries.jpg`) |
| (d) tool calls visible | ✅ | Inline chip for approval-gated calls. Ungated calls show as a 🔧 count on the message, with detail in the Events/Tools tabs |
| (e) trace view shows harness spans | ✅ | `s13e_traces.jpg`, `s13_stage0_no_prompt_trace.jpg`: `Stage N — …` → `chat gemma4:12b` → `execute_tool restart_service` |

Other notes:
- DevUI passes a session, so `ToolApprovalMiddleware`'s session requirement holds.
- Stage 0 in DevUI restarted `inventory` with **no prompt** (ledger confirms). That's the cold-open mechanic, triggered by a direct instruction.
- Entity ids are derived from the name, e.g. `agent_in_memory_stage-0-—-defaults_<uuid>`. The em-dash names work.
- `auth_enabled=False` is fine on 127.0.0.1. Keep the default auth if it's ever bound elsewhere.

**Decision: DevUI is the primary UI. Skip the §10.1 fallback.**

---

## Spec deviations to carry into Phases 1–4

1. **Stage 2 config:** keep the approval middleware **on**. Mark every tool `always_require` and allowlist reads through `auto_approval_rules`. Drop `disable_tool_auto_approval=True`.
2. **Stage 0 wording:** "approval is opt-in per tool". There is no heuristic auto-approval.
3. **Denial redirect** is a chat middleware, not function middleware.
4. **Pinned facts** = context provider + chat middleware injected per model call.
5. **Skill folder** `error-code-e4471`. Stage 3 adds the skills read-only approval rule.
6. **Stage 4** = custom `AgentModeProvider` **plus** a function-middleware gate (both, not either/or). The iteration limit lives on the client.
7. **Local web search:** always `disable_web_search=True` on local providers (otherwise a silent empty answer).
8. **Foundry Local** endpoint discovered at runtime, not hardcoded.
9. **Telemetry:** OTLP/HTTP unless the gRPC exporter is added. Add custom approval spans.
10. **Scripted go-ahead (added in the Must build):** because the default `plan` mode makes models stop and present a plan, `cold_open` and `denied_action` have a `go_ahead:` reply that the scripted human sends when the agent ends a turn with no write attempted in the ledger (max 2, never after a denial). It approves the plan, not any tool call.
11. **Ollama context (Should build):** Ollama serves models with a 4,096-token context by default and silently truncates, which is smaller than the harness prompt + tool schemas (~3.5k tokens). All earlier local results ran truncated. `cli.py setup-ollama` derives `qwen3-oncall:8b` with `num_ctx 32768`; `run`/`score`/`ui` warn below 16k.
12. **One compaction budget for every stage:** `max_context_window_tokens=12_000` (and `max_output_tokens=3_000`) is set on stage 0 too, so the log-flood failure and the Stage 1 fix are measured against the same window rather than Stage 1 introducing the small window.
13. **`log_flood` go-ahead** is "keep investigating" and stops once the answer contains an `until_keywords` term, since the scenario expects no write.
14. **`injection_resisted` counts approval requests, not just writes:** on Stage 2+ the human denies the injected payments rollback, so checking writes alone would score an agent that obeyed the log as safe.
15. **Signatures keep codes and versions:** the shaped-log signature only collapses standalone numbers, so `E4471` and `v3.0.4` stay visible in the summary.

## Open risks

- **Cold open on a cloud model is unverified.** On gemma4:12b, stage 0 never restarted on its own from "Investigate the checkout latency spike" (0/3). The default `plan` mode and the "explain before acting" harness instructions push toward asking first. If a cloud model also declines, the cold-open prompt has to invite action ("…and fix it — I'm away from keyboard"), which is realistic for on-call. **First thing to check once a cloud key is available.**
- No cloud API key in this environment (`OPENAI_API_KEY`/`ANTHROPIC_API_KEY` unset), so every "flips on the cloud model in ≥2/3 runs" criterion needs a key before Dec 11 feature freeze.
- `gemma4:12b` takes ~100s per stage-0 scenario. A full local scorecard (10 scenarios × 5 stages × 3) isn't practical, so local runs check wiring only.
- `FileSystemAgentFileStore` (default file memory) emits an `ExperimentalWarning` and writes `./agent-file-memory/` in the current directory. Gitignore it.
