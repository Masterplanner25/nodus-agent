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

The language repo's `.venv` has this package installed editable. **There is no CI in
this repo**: a local run is the only check before merge. Ruff is not configured here and
`ruff check .` reports unused imports and an unused variable. One of them,
`validate_token` unused in `executor.py`, is the symptom of the gap below.

That `.venv`'s editable install was made from an early `pyproject.toml` that declared
eight companions, so `pip show nodus-agent` still lists them under `Requires:`. The
metadata is stale; the code it loads is this checkout.

After changing a planner's output, also run `C:\dev\nodus-workflow-ai`'s
`tests/test_local_planner.py`.

## Know this before relying on the executor (checked 2026-12-05)

- **`execute()` never validates the capability token.** The class docstring's step 1,
  "Validate capability token", does not happen: a run submitted with a forged token
  (wrong `run_id`, wrong `user_id`, bad `token_hash`, empty `granted_tools`) executes its
  tools. `granted_tools` restricts nothing.
- **`approvals=`, `a2a_coordinator=` and `signing_key=` are accepted and never read.**
  Approval is only the executor's own `approve(run_id)` status change; an `ApprovalGate`
  passed in is not consulted.
- **The default signing key is random per process** (`secrets.token_hex(32)` at import,
  bound as the default of `mint_token` and `validate_token`). A token minted in one
  process fails validation in another unless both pass the same `signing_key`.
- **Integration failures are swallowed.** Listing tools, memory recall and event
  publishing are each wrapped in `except Exception: pass`. The README's "With a tool
  registry" example returns dicts from `list()`, the executor reads `t.name`, the
  `AttributeError` is swallowed, and the plan silently becomes one skipped `noop` step.
  A registry must return objects with `.name`, `.description`, `.input_schema`, and
  `get()` objects with `.handler`.

Until these change, do not describe the token or the approval argument as enforcement.
A change that makes any of them enforce turns a call that used to succeed into one that
fails: a minor at least, with a CHANGELOG entry saying so.

## Version: one place

`pyproject.toml` (`version =`). There is no `__version__` in the package. The README's
**Status** line and `llms.txt` repeat it in prose.

`llms.txt` still says "v0.1.0 — prepared, not yet published"; 0.1.0 has been on PyPI
since 2026-06-04.

## Release

Published on PyPI (0.1.0). There is **no git tag and no GitHub release** for 0.1.0,
although `CHANGELOG.md` links to `releases/tag/v0.1.0`.

1. `CHANGELOG.md` `[Unreleased]` → `[X.Y.Z] — date`; bump `pyproject.toml`, the README
   Status line and `llms.txt`.
2. Run the suite. PR to `main` and merge it (`main` requires a PR).
3. Clear `dist/` (it holds the 0.1.0 build), then `python -m build` from a clean tree and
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
