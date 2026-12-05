"""The executor enforces the capability token (#2).

Before #2, `AgentExecutor` imported `validate_token` and never called it,
never compared a step's tool with `granted_tools`, and accepted `approvals=`,
`a2a_coordinator=` and `signing_key=` without reading them. A run submitted
with a forged token executed its tools. Each test here asserts on whether a
tool actually ran, not only on what the executor returned.
"""
import pytest

from nodus_agent import (
    AgentExecutor, AgentStatus, CapabilityDenied, DuplicateSubmissionGuard,
    mint_token,
)


class _Tool:
    def __init__(self, name, calls):
        self.name = name
        self.description = f"Tool {name}"
        self.input_schema = {"type": "object", "properties": {}}
        self.handler = lambda args: calls.append(name) or {"ok": True}


class _Registry:
    def __init__(self, *names):
        self.calls = []
        self._tools = {n: _Tool(n, self.calls) for n in names}

    def get(self, name):
        return self._tools.get(name)

    def list(self, **_):
        return list(self._tools.values())


class _NamesAnyTool:
    """A planner that ignores the tools it is offered, as an LLM can."""

    def __init__(self, tool):
        self.tool = tool
        self.offered = None

    def plan(self, objective, tools, context):
        self.offered = [t["name"] for t in tools]
        return {"steps": [{"tool": self.tool, "args": {}}], "risk": "low"}


KEY = "test-signing-key"


# closes: #2
def test_a_forged_token_is_refused_and_its_tool_never_runs():
    """The issue's reproduction: wrong ids, garbage hash, nothing granted."""
    reg = _Registry("report.write")
    ex = AgentExecutor(tool_registry=reg, signing_key=KEY)
    forged = mint_token("run-x", "someone-else", granted_tools=[], signing_key=KEY).to_dict()
    forged["token_hash"] = "0" * 64
    with pytest.raises(CapabilityDenied):
        ex.submit("use report.write", "u1", capability_token=forged, auto_approve=True)
    assert reg.calls == []


# closes: #2
def test_a_token_altered_in_the_store_fails_the_run_before_any_tool():
    reg = _Registry("report.write", "admin.wipe")
    ex = AgentExecutor(tool_registry=reg, signing_key=KEY)
    run = ex.submit("use report.write and admin.wipe", "u1",
                    granted_tools=["report.write"], auto_approve=True)
    run.capability_token["granted_tools"] = ["report.write", "admin.wipe"]  # widen it
    ex._run_store.save(run)

    with pytest.raises(CapabilityDenied, match="signature"):
        ex.execute(run.id)
    assert reg.calls == []
    stored = ex._run_store.get(run.id)
    assert stored.status == AgentStatus.FAILED
    assert "capability token refused" in stored.error_message


# closes: #2
def test_nothing_granted_means_no_tool_runs():
    reg = _Registry("report.write")
    ex = AgentExecutor(tool_registry=reg)
    run = ex.submit("use report.write", "u1", auto_approve=True)
    result = ex.execute(run.id)
    assert reg.calls == []
    assert [s["tool"] for s in result["step_results"]] == ["noop"]
    assert ex._run_store.get(run.id).status == AgentStatus.COMPLETED


def test_a_granted_tool_runs():
    reg = _Registry("report.write")
    ex = AgentExecutor(tool_registry=reg)
    run = ex.submit("use report.write", "u1", granted_tools=["report.write"], auto_approve=True)
    ex.execute(run.id)
    assert reg.calls == ["report.write"]


# closes: #2
def test_the_planner_is_offered_only_granted_tools_and_an_ungranted_step_fails_the_run():
    reg = _Registry("report.write", "admin.wipe")
    planner = _NamesAnyTool("admin.wipe")
    ex = AgentExecutor(tool_registry=reg, planner=planner)
    run = ex.submit("anything", "u1", granted_tools=["report.write"], auto_approve=True)
    with pytest.raises(CapabilityDenied, match="admin.wipe"):
        ex.execute(run.id)
    assert planner.offered == ["report.write"]
    assert reg.calls == []
    assert ex._run_store.get(run.id).status == AgentStatus.FAILED


def test_a_caller_minted_token_with_the_executors_key_is_used():
    reg = _Registry("report.write")
    ex = AgentExecutor(tool_registry=reg, signing_key=KEY)
    token = mint_token("run-42", "u1", granted_tools=["report.write"], signing_key=KEY)
    run = ex.submit("use report.write", "u1", capability_token=token.to_dict(), auto_approve=True)
    assert run.id == "run-42"
    ex.execute(run.id)
    assert reg.calls == ["report.write"]


# closes: #2
def test_a_token_signed_with_another_key_is_refused():
    """What a token minted by another process's default key looks like."""
    ex = AgentExecutor(tool_registry=_Registry("report.write"), signing_key=KEY)
    token = mint_token("run-42", "u1", granted_tools=["report.write"], signing_key="other")
    with pytest.raises(CapabilityDenied, match="signature"):
        ex.submit("use report.write", "u1", capability_token=token.to_dict())


def test_a_token_cannot_replace_an_existing_run():
    ex = AgentExecutor(signing_key=KEY)
    token = mint_token("run-42", "u1", signing_key=KEY).to_dict()
    ex.submit("first", "u1", capability_token=token)
    with pytest.raises(ValueError, match="already exists"):
        ex.submit("second", "u1", capability_token=token)


def test_token_and_granted_tools_together_are_refused():
    ex = AgentExecutor(signing_key=KEY)
    token = mint_token("run-42", "u1", signing_key=KEY).to_dict()
    with pytest.raises(ValueError, match="not both"):
        ex.submit("x", "u1", capability_token=token, granted_tools=["a"])


# closes: #2
@pytest.mark.parametrize("argument", ["approvals", "a2a_coordinator"])
def test_arguments_that_were_never_read_are_gone(argument):
    with pytest.raises(TypeError):
        AgentExecutor(**{argument: object()})


def test_a_refused_token_at_execute_releases_the_dedup_slot():
    guard = DuplicateSubmissionGuard(window_seconds=300)
    ex = AgentExecutor(dedup_guard=guard, signing_key=KEY)
    run = ex.submit("same", "u1", auto_approve=True)
    run.capability_token["user_id"] = "u2"
    ex._run_store.save(run)
    with pytest.raises(CapabilityDenied):
        ex.execute(run.id)
    ex.submit("same", "u1")  # would raise GuardrailViolation if still held
