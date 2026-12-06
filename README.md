# nodus-agent

**Full AI agent execution lifecycle for Nodus AI systems.**

Provides the plan → approve → execute pipeline with HMAC-signed capability
tokens, duplicate-submission guardrails, and a pluggable planner backend.
No required external dependencies — all integrations (LLM client, memory,
events) are injected at construction time. **A run can call only the tools its
capability token grants**, and grants none unless you say so.

> **Status:** v0.3.0 — published on [PyPI](https://pypi.org/project/nodus-agent/).

---

## Install

```bash
pip install nodus-agent
```

---

## What it provides

| Component | Purpose |
|---|---|
| `AgentRun` / `InMemoryAgentRunStore` | Run state machine: `PENDING_APPROVAL → APPROVED → EXECUTING → COMPLETED/FAILED` |
| `mint_token` / `validate_token` | HMAC-SHA256 capability tokens scoped to a run and user |
| `LocalPlanner` | Heuristic planner — zero deps, matches tool names from objective text, one step each in order of mention |
| `LLMPlanner` | LLM-backed planner — accepts any client with a `.chat()` method |
| `AgentExecutor` | Orchestrates submit → approve → execute; enforces each run's token |
| `DuplicateSubmissionGuard` | Blocks concurrent identical submissions per user |
| `check_risk_policy` | Raises `GuardrailViolation` if plan risk exceeds allowed level |

---

## Quick start

```python
from nodus_agent import AgentExecutor, LocalPlanner, AgentStatus

executor = AgentExecutor()
run = executor.submit("Summarise last week's sales data", user_id="u1")
# run.status == AgentStatus.PENDING_APPROVAL

executor.approve(run.id)
result = executor.execute(run.id)
# result == {"objective": ..., "plan": {...}, "step_results": [...], "steps_completed": N}
# run.status == AgentStatus.COMPLETED
```

### Auto-approve for automated pipelines

```python
run = executor.submit("Routine cleanup", "u1", auto_approve=True)
executor.execute(run.id)
```

### With a tool registry

A run calls only the tools it is granted. Without `granted_tools` it can plan
and finish but calls nothing.

```python
from types import SimpleNamespace
from nodus_agent import AgentExecutor

def my_tool(args):
    return {"result": "done"}

tool = SimpleNamespace(name="my.tool", description="does a thing",
                       input_schema={"type": "object"}, handler=my_tool)

class SimpleRegistry:
    # list() returns objects with .name/.description/.input_schema;
    # get() returns one with .handler.
    def list(self, **_): return [tool]
    def get(self, name): return tool if name == tool.name else None

executor = AgentExecutor(tool_registry=SimpleRegistry())
run = executor.submit("use my.tool", "u1", granted_tools=["my.tool"], auto_approve=True)
executor.execute(run.id)["step_results"]
# [{"tool": "my.tool", "status": "success", "result": {"result": "done"}}]
```

A step naming a tool the run was not granted raises `CapabilityDenied` and
fails the run. The planner is only offered granted tools, so this means the
planner went off the list.

---

## Capability tokens

```python
from nodus_agent import mint_token, validate_token

token = mint_token(
    run_id="run-abc",
    user_id="u1",
    granted_tools=["memory.read", "memory.write"],
    allowed_capabilities=["memory.read", "memory.write"],
    ttl_hours=1,
)

result = validate_token(token.to_dict(), run_id="run-abc", user_id="u1")
# {"ok": True, "granted_tools": [...], "allowed_capabilities": [...]}
```

Tokens are HMAC-SHA256 signed over the payload. Tampering with any field
causes `validate_token` to return `{"ok": False, "error": "invalid token signature"}`.

**The executor uses them.** `submit(..., granted_tools=[...])` mints the run's
token with the executor's `signing_key`; or mint one yourself with the same key
and pass `capability_token=token.to_dict()`, and the run takes its `run_id`.
`execute` validates the token again and raises `CapabilityDenied` if it fails.

The default signing key is generated once per process. Give every executor
that shares a run store the same `signing_key`, or a run submitted by one
process will be refused by another.

---

## LLM-backed planning

```python
from nodus_agent import AgentExecutor, LLMPlanner

# Any object with a .chat(messages, max_tokens) method
class MyLLMClient:
    def chat(self, messages, max_tokens=1024):
        # call OpenAI / Anthropic / local model
        return '{"steps": [{"tool": "memory.read", "args": {}}]}'

executor = AgentExecutor(planner=LLMPlanner(MyLLMClient()))
```

`LLMPlanner` falls back to `LocalPlanner` if the LLM call fails, or if its
response can't be used: not a JSON object, `steps` not a list of objects each
with a string `tool`, or **more steps than `max_steps`** (default 10, at least 1).
A plan that's too long is refused, not truncated, because a cut-off plan may
stop halfway through a sequence. The fallback is held to `max_steps` too. If
`LocalPlanner`'s plan, one step per tool the objective mentions, would be
longer, the plan is a single `noop` step, which calls no tool. So an
`LLMPlanner` never gives the executor more than `max_steps` steps. Through 0.2.0
the limit was only asked for in the prompt, and every step the LLM returned ran
(#6).

---

## Guardrails

```python
from nodus_agent import (
    DuplicateSubmissionGuard, GuardrailViolation, check_risk_policy,
)

guard = DuplicateSubmissionGuard(window_seconds=300)
guard.check(user_id, objective)          # raises GuardrailViolation if duplicate
guard.register(user_id, objective, run_id)
guard.release(user_id, objective)        # call when run completes

check_risk_policy(plan, allowed_risk_levels=("low", "medium"))
# raises GuardrailViolation if plan["risk"] not in allowed_risk_levels
```

`AgentExecutor` checks every plan's `risk` before running a step. The levels
it accepts are `allowed_risk_levels`, default `("low", "medium")`:

```python
strict = AgentExecutor(allowed_risk_levels=("low",))   # a "medium" plan fails the run
```

- **Case:** levels compare case-insensitively.
- **Plain strings are refused:** `allowed_risk_levels="low"` raises
  `TypeError`, because `risk in "low"` would be a substring test that `"lo"`
  passes. Write `("low",)`.
- **The risk is self-reported by the planner.** A plan without `risk` counts as
  `"low"`, and an LLM planner can label any plan `"low"`. This guardrail is only
  as strong as the planner's honesty: use `granted_tools` to limit what a run
  can do.

Through 0.2.0 the executor always used the default, and the levels couldn't be
configured (#7).

---

## Run state machine

```
PENDING_APPROVAL → APPROVED → EXECUTING → COMPLETED
                                        ↘ FAILED
```

```python
run.is_terminal   # True for COMPLETED and FAILED
run.approved_at   # datetime | None
run.completed_at  # datetime | None
run.result        # output dict | None
```

---

## Compatibility

Code meets this package in three places: the objects you pass to
`AgentExecutor`, the plans a planner produces, and the capability tokens.

**What the executor calls on what you pass it** (duck-typed; nothing is
subclassed):

| Argument | Used as |
|---|---|
| `tool_registry` | `list()` → objects with `.name`, `.description`, `.input_schema`; `get(name)` → an object with `.handler(args)` |
| `planner` | `plan(objective, tools, context)` → a plan dict (below) |
| `LLMPlanner(client)` | `client.chat(messages, max_tokens=...)` → a JSON string |
| `run_store` | `save(run)`, `get(run_id)`. The `AgentRunStore` protocol also has `list_by_user` and `delete`, which the executor doesn't call |
| `memory_store` | passed to `nodus_memory.recall_async(objective, user_id, store, limit=5)` |
| `event_bus` | `publish(...)` |
| `dedup_guard` | `check`, `register`, `release` (see Guardrails) |

Listing tools, memory recall and event publishing swallow their exceptions, so
a registry that returns the wrong shape gives the planner no tools rather than
an error.

**The plan shape:** a dict with `objective`, `steps` (each
`{"tool", "args", "description"}`), `planner` and `risk`. nodus-workflow-ai
runs `LocalPlanner`'s output through its plan validator unchanged. CI's
`dependents` job runs that test against every change here.

**Step order is part of the plan.** A consumer that runs steps in sequence runs
them in list order: nodus-workflow-ai chains steps that have no `after` by
position. `LocalPlanner` orders its steps by where the objective first mentions
each tool, with ties broken by the order of `tools`, so the same input gives the
same plan in every process. Through 0.2.0 the order followed per-process string
hashing (#8). Changing a planner's ordering rule is a breaking change.

**What counts as breaking:**

| Change | Effect on existing code | Kind |
|---|---|---|
| The executor calls a new method on an integration, or a new required argument | Integrations that lack it break, often silently (see above) | Breaking |
| A plan key removed or renamed, or a step's keys changed | Custom planners and nodus-workflow-ai disagree with the executor | Breaking |
| The token payload, signing or `to_dict()` keys change | Tokens minted by the previous release stop validating | Breaking |
| Enforcement **loosened**: a tool, token or run refused before now runs | Not a compatibility question but a security one | Needs a security note |
| New optional constructor argument, planner or guardrail | None | Compatible |

Before 1.0, a compatible change takes a patch release and a breaking change a
minor release (0.x → 0.x+1). A breaking change's CHANGELOG entry opens by saying
what breaks. A change that loosens enforcement also says so there, as 0.2.0's
tightening did.

---

## Design

- **No required dependencies.** All five modules are pure stdlib. Integrations
  (LLM client, memory store, event bus) are passed as optional constructor
  arguments. There is no approvals or A2A integration: approval is
  `executor.approve(run_id)`.
- **Pluggable planner.** Any object implementing `plan(objective, tools, context) → dict`
  satisfies `PlannerBackend`.
- **Thread-safe.** `InMemoryAgentRunStore` and `DuplicateSubmissionGuard` use
  `threading.Lock`.

---

## Development

```bash
pip install -e ".[dev]"
pytest tests/ -q
```

---

## License

MIT — see [LICENSE](LICENSE).
