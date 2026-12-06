# Contributing to nodus-agent

## Setup

```bash
git clone https://github.com/Masterplanner25/nodus-agent.git
cd nodus-agent
pip install -e ".[dev]"
```

## Running tests

```bash
pytest tests/ -q
```

## Code style

- Python 3.11+
- No required external dependencies in the main package (stdlib only)
- All integrations injected as optional constructor arguments
- Type hints on all public functions and methods

## Security-sensitive changes

`AgentExecutor` enforces each run's capability token at submit, at execute, and
per step (#2). `tests/test_capability_enforcement.py` asserts whether a tool *ran*,
with one test per enforcement point. A change that removes or weakens one of
those points must say so in the PR and the CHANGELOG. Don't add a constructor
argument the executor accepts but doesn't use: an accepted-and-ignored security
argument is what #2 was.

## Changing the plan shape or an integration

Custom planners, tool registries and nodus-workflow-ai depend on the plan dict
and on what the executor calls. Read [Compatibility](README.md#compatibility) in
the README first, and in the PR say what existing code has to change.

## Submitting changes

`main` is protected. Every change goes through a pull request, including the
maintainer's.

1. Fork the repo, or create a branch from `main`.
2. Add tests for any new behaviour.
3. Add an entry under `## [Unreleased]` in `CHANGELOG.md`, in the same PR.
4. Open a pull request saying what changes and why.
5. CI (`.github/workflows/ci.yml`) runs two jobs:
   - **`test`**:
     - pytest on Python 3.11, 3.12 and 3.13;
     - builds the wheel and sdist and checks them with `twine check`;
     - installs the wheel in a clean venv and checks that a granted tool runs
       and an ungranted one is refused.
   - **`dependents`**: nodus-workflow-ai's `LocalPlanner` test against your
     branch. It fails if the test is skipped.

   The PR can merge only when `test` passes and the branch is up to date with
   `main`. Use "Update branch" on the PR if it falls behind. `dependents` isn't
   required, but a failure there usually means the plan shape changed.
