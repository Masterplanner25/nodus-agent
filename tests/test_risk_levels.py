"""#7: `AgentExecutor(allowed_risk_levels=...)` sets which plan risks run.

As in test_capability_enforcement.py, these assert whether a tool *ran*, not
only what was raised."""
import pytest

from nodus_agent import AgentExecutor, check_risk_policy, GuardrailViolation


class Tool:
    def __init__(self, ran):
        self.name, self.description, self.input_schema = "fetch", "fetch", {}
        self._ran = ran

    def handler(self, args):
        self._ran.append("fetch")
        return "ok"


class Registry:
    def __init__(self, ran):
        self.tool = Tool(ran)

    def list(self):
        return [self.tool]

    def get(self, name):
        return self.tool if name == "fetch" else None


class RiskPlanner:
    def __init__(self, risk):
        self.risk = risk

    def plan(self, objective, tools, context):
        plan = {"objective": objective, "steps": [{"tool": "fetch", "args": {}, "description": ""}]}
        if self.risk is not None:
            plan["risk"] = self.risk
        return plan


def _run(risk, **executor_kwargs):
    ran = []
    ex = AgentExecutor(planner=RiskPlanner(risk), tool_registry=Registry(ran), **executor_kwargs)
    run = ex.submit("go", "u1", granted_tools=["fetch"], auto_approve=True)
    try:
        ex.execute(run.id)
        blocked = False
    except RuntimeError as exc:
        assert "Risk policy blocked execution" in str(exc)
        blocked = True
    return blocked, ran


@pytest.mark.parametrize("risk, blocked", [
    ("low", False), ("medium", False), (None, False), ("high", True), ("critical", True),
])
def test_the_default_is_unchanged(risk, blocked):
    assert _run(risk) == (blocked, [] if blocked else ["fetch"])


def test_a_stricter_executor_blocks_medium_before_any_tool_runs():
    # Through 0.2.0 there was no way to say this; medium always ran.
    assert _run("medium", allowed_risk_levels=("low",)) == (True, [])
    assert _run("low", allowed_risk_levels=("low",)) == (False, ["fetch"])


def test_a_looser_executor_runs_high():
    assert _run("high", allowed_risk_levels=("low", "medium", "high")) == (False, ["fetch"])


def test_levels_compare_case_insensitively():
    assert _run("HIGH", allowed_risk_levels=("High",)) == (False, ["fetch"])
    assert _run("Medium", allowed_risk_levels=["LOW"]) == (True, [])


def test_a_plan_without_risk_counts_as_low():
    # Self-reported: a planner that omits risk passes any executor allowing "low".
    assert _run(None, allowed_risk_levels=("low",)) == (False, ["fetch"])
    assert _run(None, allowed_risk_levels=("medium",)) == (True, [])


def test_a_plain_string_is_refused():
    # "lo" in "low" is True: a string would make the check a substring test.
    with pytest.raises(TypeError, match="not the string 'low'"):
        AgentExecutor(allowed_risk_levels="low")
    with pytest.raises(TypeError):
        check_risk_policy({"risk": "lo"}, allowed_risk_levels="low")


@pytest.mark.parametrize("bad", [(), [], ("low", ""), ("low", 3)])
def test_empty_or_non_string_levels_are_refused(bad):
    with pytest.raises(ValueError, match="non-empty strings"):
        AgentExecutor(allowed_risk_levels=bad)


def test_check_risk_policy_keeps_its_default():
    check_risk_policy({"risk": "medium"})
    with pytest.raises(GuardrailViolation):
        check_risk_policy({"risk": "high"})
