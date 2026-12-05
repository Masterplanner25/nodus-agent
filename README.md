# nodus-agent

**Full AI agent execution lifecycle for Nodus AI systems.**

Provides the plan → approve → execute pipeline with HMAC-signed capability
tokens, duplicate-submission guardrails, and a pluggable planner backend.
No required external dependencies — all integrations (LLM client, memory,
events) are injected at construction time. **A run can call only the tools its
capability token grants**, and grants none unless you say so.

> **Status:** v0.1.0 — published on [PyPI](https://pypi.org/project/nodus-agent/).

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
| `LocalPlanner` | Heuristic planner — zero deps, matches tool names from objective text |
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

`LLMPlanner` falls back to `LocalPlanner` if the LLM call fails.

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
