# nodus-agent — Claude instructions

## What this is, and where it sits

An agent-run lifecycle: `AgentExecutor` (`submit` → `approve` → `execute` /
`execute_async`), the `AgentRun` state machine (PENDING_APPROVAL → APPROVED → EXECUTING
→ COMPLETED/FAILED) with `InMemoryAgentRunStore`, HMAC-SHA256 `CapabilityToken`s
(`mint_token` / `validate_token`), two planners (`LocalPlanner`, `LLMPlanner`), and
guardrails (`DuplicateSubmissionGuard`, `check_risk_policy`). Pure stdlib. Published to
**PyPI** as `nodus-agent`.

Where it sits:

- It does **not** depend on `nodus-lang` and is **not** a registered dependent (absent
  from `tools/nodus_lang_dependents.json` in `C:\dev\Coding Language`).
- **It declares no dependencies**, neither here nor in the published 0.1.0. The language
  repo's `docs/ecosystem/PACKAGE_QUICK_REF.md` lists "nodus-state, nodus-retry" as key
  deps; that is not true of the code. Integrations are duck-typed constructor arguments.
  The one companion import is `from nodus_memory import recall_async`, lazily, inside
  `_run_plan`, when a `memory_store` is passed.
- **Who uses it:** `nodus-workflow-ai` (a registered nodus-lang dependent, extra
  `agent`) validates `LocalPlanner().plan(...)` output unchanged in
  `tests/test_local_planner.py`; that test skips when this package is absent, so a change
  to the plan shape (`objective`, `steps` of `{tool, args, description}`, `planner`,
  `risk`) breaks it only where both
  are installed. `nodus-sdk` (extra `agent`) only checks that `nodus_agent` imports.
  `claw` declares `nodus-agent>=0.1.0`.
- **The spec is not this package.** `docs/ecosystem/NODUS_AGENT.md` in the language repo
  describes the scaffold in its `packages/nodus-agent/`, now distribution
  `nodus-agent-spec`, module `nodus_agent_spec`. Until the language's #1154 it shipped a
  module named `nodus_agent`, and installing it put the scaffold over this package.
  If `import nodus_agent` ever resolves outside `C:\dev\nodus-agent`, check that first.

## Running and testing

```powershell
cd C:\dev\nodus-agent
& "C:/dev/Coding Language/.venv/Scripts/python.exe" -m pytest -q
```

The language repo's `.venv` has this package installed editable.

**CI** (`.github/workflows/ci.yml`, since 2026-12-06) has two jobs:
- **`test`**, the required status check on `main` (branches up to date, applied to
  admins). It runs pytest on Python 3.11, 3.12 and 3.13, the versions the classifiers
  list; a new classifier needs a matching version in the job. It builds the wheel and
  sdist and runs `twine check`. From `/tmp`, it installs the wheel and checks that it
  ships `py.typed` and `LICENSE`, and that a granted tool runs while an ungranted one
  raises `CapabilityDenied` without running. If the job is renamed, the protection rule
  has to change with it.
- **`dependents`**, not required. It runs nodus-workflow-ai's
  `tests/test_local_planner.py` against this checkout, and fails if that test *skips*
  (it skips when `nodus_agent` doesn't import, which would otherwise pass silently).

Ruff is not configured here and
`ruff check .` reports unused imports and an unused variable. (Before 0.2.0 one of
them was `validate_token` unused in `executor.py`, the symptom of the gap below.)

After changing a planner's output, also run `C:\dev\nodus-workflow-ai`'s
`tests/test_local_planner.py`.

## The executor enforces the token (#2, released in 0.2.0)

Until #2, `execute()` validated nothing: a forged token ran its tools, and
`approvals=` / `a2a_coordinator=` / `signing_key=` were stored and never read. Now:

- `submit` mints the token from `granted_tools` (default **none**) with the executor's
  `signing_key`, or validates a caller-minted `capability_token` and adopts its `run_id`.
- `execute` validates it again (the run store is outside the executor), and the planner
  is offered only granted tools; a step naming another tool raises `CapabilityDenied`.
- `approvals=` and `a2a_coordinator=` are gone. Do not add an integration argument the
  executor does not use: an accepted-and-ignored security argument is what #2 was.
- `tests/test_capability_enforcement.py` asserts whether a tool *ran*. Each enforcement
  point (submit, execute, per step) has a test that fails if that point is removed.

Still true:

- **The default signing key is random per process** (`secrets.token_hex(32)` at
  import). Executors sharing a run store across processes must share `signing_key`.
- **Integration failures are swallowed.** Listing tools, memory recall and event
  publishing are each wrapped in `except Exception: pass`, so a registry whose `list()`
  returns dicts instead of objects with `.name` silently offers the planner nothing.
  A registry must return objects with `.name`, `.description`, `.input_schema`, and
  `get()` objects with `.handler`.

## Version: one place

`pyproject.toml` (`version =`). There is no `__version__` in the package. The README's
**Status** line and `llms.txt` repeat it in prose.

## Release

Published on PyPI (0.1.0, 0.2.0, 0.3.0). 0.2.0 is the first release with a git tag and a
GitHub release; 0.1.0 has neither, so its CHANGELOG link points at PyPI.

1. `CHANGELOG.md` `[Unreleased]` → `[X.Y.Z] — date`; bump `pyproject.toml`, the README
   Status line and `llms.txt`.
2. Run the suite. PR to `main` and merge it (`main` requires a PR).
3. Clear `dist/` (it may hold an older build), then `python -m build` from a clean tree and
   `python -m twine check dist/*`.
4. `python -m twine upload dist/*` (account-scoped token in `~/.pypirc`).
   **Never write a token into any file in any repo.**
5. Tag `vX.Y.Z` and create the GitHub release **only after** the upload succeeds.
6. `pip install nodus-agent==X.Y.Z` in a fresh venv to confirm. PyPI's JSON API and
   simple index lag for minutes after an upload; that is not a failed upload.

## Repo mechanics

- **Default branch is `main`.** Branch, PR, the user merges. Commit with the
  `Co-Authored-By: Claude <model you are running> <noreply@anthropic.com>` trailer.
- A commit or PR body with `fix`/`close`/`resolve` before `#N` closes issue N on merge,
  even after "not". Only use them for issues the change resolves.
- `CHANGELOG.md` entries go in `[Unreleased]` in the same PR as the change.
- `Session Handoff Summary.md` at the root is gitignored: local notes on where work
  stopped, replaced each session, never committed.
- Write files containing backslashes with the editor tools, not shell heredocs.
