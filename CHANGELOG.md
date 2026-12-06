# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning: [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

---

## [0.3.0] — 2026-12-06

**A call that worked can now behave differently:**
- an `LLMPlanner` plan longer than `max_steps`, which used to run in full, is
  refused and replaced by the fallback;
- `LLMPlanner(max_steps=0)` now raises;
- `check_risk_policy(plan, allowed_risk_levels="low")`, with a plain string,
  now raises `TypeError`. A string made the check a substring test, so `"lo"`
  passed;
- `LocalPlanner`'s steps come in a fixed order (the order of mention), where it
  used to vary from process to process.

Under the README's Compatibility rules those make this a minor release. None of
them loosens enforcement.

### Fixed

- **#8: `LocalPlanner`'s step order changed from process to process.** It built the
  steps by iterating a set of tool names, so their order followed per-process
  string hashing, not `tools` or the objective. A consumer that runs steps in
  sequence (nodus-workflow-ai chains steps without `after` by position) ran them in
  a different order on different runs. Steps now follow the order the objective
  first mentions each tool, with ties broken by the order of `tools`, so the same
  input gives the same plan everywhere. A tool listed twice still gives one step,
  and a `tools` entry whose `name` isn't a string is skipped; it used to make
  `plan()` raise `AttributeError`.

- **#6: `LLMPlanner(max_steps=N)` didn't limit the plan.** The limit was only asked
  for in the prompt. The parsed plan was returned as-is, and `AgentExecutor` ran
  every step, so an LLM that ignored the instruction got as many tool calls as it
  returned. Each step was still checked against the run's granted tools, so this
  widened how many times a tool ran, not which tools. Now:
  - `LLMPlanner.plan()` refuses a plan with more than `max_steps` steps, or a
    malformed one (`steps` not a list of objects each with a string `tool`), and
    falls back to `LocalPlanner`, as for any unusable response. It refuses rather
    than truncating, so a sequence isn't cut off halfway.
  - The fallback is held to the same limit: if `LocalPlanner`'s plan would be longer,
    the plan is a single `noop` step.
  - `max_steps < 1` raises `ValueError`.

### Added

- **`AgentExecutor(allowed_risk_levels=...)` (#7).** The executor checked every plan
  against `check_risk_policy`'s default `("low", "medium")`, with no way to make it
  stricter or looser short of overriding a private method. The new keyword-only
  argument sets the levels, with the same default.
  - Levels compare case-insensitively, in the executor and in `check_risk_policy`;
    before, an allowed level written `"Low"` matched nothing.
  - A plain string, or an empty or non-string level, is refused.
  - The docs now say the risk is self-reported by the planner: a plan without
    `risk` counts as `"low"`.
- **`py.typed`.** The package already had type hints, but without this marker mypy
  and other type checkers ignored them in an installed copy.
- **PyPI metadata.** Adds classifiers (Python 3.11–3.13, `Typing :: Typed`), keywords,
  and Changelog and Issues links. `license` is now the SPDX expression `"MIT"` rather
  than the deprecated `{ text = ... }` table.
- **README: "Compatibility".** Lists what the executor calls on each integration, the
  plan shape nodus-workflow-ai relies on, and which changes break existing code or
  loosen enforcement.

### Changed

- **`SECURITY.md`: 0.2.x is the supported version.** It still listed only 0.1.x, the
  release without capability enforcement (#2).

---

## [0.2.0] — 2026-12-05

**Calls that worked can now fail**: a run calls only the tools its token
grants, and a run submitted without `granted_tools` is granted none. Passing
`approvals=` or `a2a_coordinator=` to `AgentExecutor` is a `TypeError`. That
is why this is a minor.

### Fixed

- **#2: `AgentExecutor` enforced none of the security inputs it accepted.**
  It imported `validate_token` and never called it, never compared a step's
  tool with the token's `granted_tools`, and stored `approvals=`,
  `a2a_coordinator=` and `signing_key=` without reading them. A run submitted
  with a forged token executed its tools.
  - `submit` mints the run's token from `granted_tools` (default: none) with
    the executor's `signing_key`, or validates a caller-minted
    `capability_token` (the run takes its `run_id`; an existing run id is
    refused).
  - `execute` validates the token again before anything runs. A token that
    fails marks the run `FAILED` and raises `CapabilityDenied`.
  - The planner is offered only granted tools; a step naming any other tool
    raises `CapabilityDenied` and fails the run.
  - `approvals=` and `a2a_coordinator=` are removed rather than left looking
    configured.

### Added

- `CapabilityDenied`, exported from `nodus_agent`.
- `AgentExecutor.submit(..., granted_tools=[...])`.

---

## [0.1.0] — 2026-05-30

Initial release.

### Added

- **AgentRun** — persistent run record with status state machine
  (`PENDING_APPROVAL → APPROVED → EXECUTING → COMPLETED/FAILED`).
  Fields: `id`, `user_id`, `objective`, `plan`, `result`, `capability_token`,
  `created_at`, `approved_at`, `completed_at`. `is_terminal`, `objective_preview`.
  `transition(status)` records timestamps on transition.

- **InMemoryAgentRunStore** — thread-safe dict-backed `AgentRunStore` implementation.
  `save`, `get`, `list_by_user`, `list_by_status`.

- **CapabilityToken** — HMAC-SHA256 signed token scoped to `(run_id, user_id)`.
  Fields: `run_id`, `user_id`, `granted_tools`, `allowed_capabilities`,
  `expires_at`. `to_dict()` / `from_dict()`.

- **`mint_token()`** — issue a signed `CapabilityToken`.
  **`validate_token()`** — verify signature, run_id, user_id, and expiry;
  returns `{"ok": bool, ...}`.

- **LocalPlanner** — heuristic planner with zero deps. Extracts tool names
  mentioned in the objective; falls back to a single noop step. Always sets
  `risk: "low"`.

- **LLMPlanner** — accepts any object with a `.chat(messages, max_tokens)`
  method. Falls back to `LocalPlanner` on any failure.

- **AgentExecutor** — orchestrates the full lifecycle.
  `submit(objective, user_id, auto_approve?)` → `AgentRun`.
  `approve(run_id)` → transitions to `APPROVED`.
  `execute(run_id)` → runs plan steps, returns result dict, transitions to
  `COMPLETED`/`FAILED`. `execute_async(run_id)` — async variant.
  All integrations optional: `tool_registry`, `memory_store`, `event_bus`,
  `approvals`, `a2a_coordinator`, `planner`, `run_store`, `dedup_guard`.

- **DuplicateSubmissionGuard** — blocks concurrent identical `(user_id, objective)`
  submissions within `window_seconds`. `check`, `register`, `release`.

- **`check_risk_policy()`** — raises `GuardrailViolation` if `plan["risk"]` is
  not in `allowed_risk_levels`.

- **28 tests** covering all components.

- **No required dependencies** — pure stdlib; all integrations injected.

[0.3.0]: https://github.com/Masterplanner25/nodus-agent/releases/tag/v0.3.0
[0.2.0]: https://github.com/Masterplanner25/nodus-agent/releases/tag/v0.2.0
[0.1.0]: https://pypi.org/project/nodus-agent/0.1.0/
