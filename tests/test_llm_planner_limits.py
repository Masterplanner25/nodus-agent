"""#6: `LLMPlanner(max_steps=N)` limits the plan, and the executor never runs more
than N steps from it."""
import json

import pytest

from nodus_agent import AgentExecutor, LLMPlanner


class FakeLLM:
    """Returns a fixed response, whatever it is asked."""

    def __init__(self, response):
        self.response = response if isinstance(response, str) else json.dumps(response)

    def chat(self, messages, **kw):
        return self.response


def _steps(n, tool="noop"):
    return {"steps": [{"tool": tool, "args": {}, "description": f"s{i}"} for i in range(n)]}


class Tool:
    def __init__(self, name, ran):
        self.name, self.description, self.input_schema = name, name, {}
        self._ran = ran

    def handler(self, args):
        self._ran.append(self.name)
        return "ok"


class Registry:
    def __init__(self, names, ran):
        self.tools = {n: Tool(n, ran) for n in names}

    def list(self):
        return list(self.tools.values())

    def get(self, name):
        return self.tools.get(name)


@pytest.mark.parametrize("n", [1, 2])
def test_a_plan_within_max_steps_is_used(n):
    plan = LLMPlanner(FakeLLM(_steps(n)), max_steps=2).plan("do it", [], {})
    assert plan["planner"] == "llm"
    assert len(plan["steps"]) == n


def test_a_plan_over_max_steps_is_refused():
    plan = LLMPlanner(FakeLLM(_steps(5)), max_steps=2).plan("do it", [], {})
    # Through 0.2.0: 5 steps, planner "llm".
    assert plan["planner"] == "local"
    assert len(plan["steps"]) <= 2


def test_the_executor_never_runs_more_than_max_steps():
    ran = []
    registry = Registry(["fetch"], ran)
    ex = AgentExecutor(planner=LLMPlanner(FakeLLM(_steps(5, "fetch")), max_steps=2),
                       tool_registry=registry)
    run = ex.submit("do it", "u1", granted_tools=["fetch"], auto_approve=True)
    result = ex.execute(run.id)
    # Through 0.2.0: steps_completed 5, fetch ran 5 times.
    assert result["steps_completed"] <= 2
    assert len(ran) <= 2


def test_the_fallback_plan_is_held_to_max_steps_too():
    # LocalPlanner makes one step per tool the objective mentions: three here.
    tools = [{"name": n, "description": ""} for n in ("alpha", "beta", "gamma")]
    plan = LLMPlanner(FakeLLM(_steps(5)), max_steps=2).plan("alpha beta gamma", tools, {})
    assert len(plan["steps"]) <= 2
    assert [s["tool"] for s in plan["steps"]] == ["noop"]


def test_a_fallback_plan_within_max_steps_is_kept():
    tools = [{"name": "alpha", "description": ""}]
    plan = LLMPlanner(FakeLLM("not json"), max_steps=2).plan("run alpha", tools, {})
    assert [s["tool"] for s in plan["steps"]] == ["alpha"]


@pytest.mark.parametrize("response", [
    {"steps": "fetch everything"},                    # not a list
    {"steps": ["fetch"]},                             # a step that is not an object
    {"steps": [{"args": {}}]},                        # no tool
    {"steps": [{"tool": 7, "args": {}}]},             # tool not a string
    {"plan": []},                                     # no steps at all
])
def test_a_malformed_plan_is_refused(response):
    plan = LLMPlanner(FakeLLM(response), max_steps=5).plan("do it", [], {})
    assert plan["planner"] == "local"


@pytest.mark.parametrize("bad", [0, -1])
def test_max_steps_below_one_is_refused_at_construction(bad):
    with pytest.raises(ValueError, match=f"max_steps must be at least 1, got {bad}"):
        LLMPlanner(FakeLLM(_steps(1)), max_steps=bad)
