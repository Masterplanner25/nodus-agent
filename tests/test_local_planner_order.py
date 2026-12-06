"""#8: LocalPlanner's steps come in a fixed order: the order the objective
mentions the tools, ties broken by the order of `tools`. Not set order, which
follows per-process string hashing."""
import os
import subprocess
import sys

from nodus_agent import LocalPlanner


def _tools(*names):
    return [{"name": n} for n in names]


def _order(objective, tools):
    return [s["tool"] for s in LocalPlanner().plan(objective, tools, {})["steps"]]


def test_steps_follow_the_order_of_mention_not_of_tools():
    tools = _tools("report", "analyze", "fetch")
    assert _order("fetch the page, analyze it, then report", tools) == ["fetch", "analyze", "report"]


def test_a_tie_keeps_the_order_of_tools():
    # Both names first appear at index 0.
    assert _order("memory.read the notes", _tools("memory.read", "memory")) == ["memory.read", "memory"]
    assert _order("memory.read the notes", _tools("memory", "memory.read")) == ["memory", "memory.read"]


def test_a_tool_listed_twice_gives_one_step():
    assert _order("fetch it", _tools("fetch", "fetch")) == ["fetch"]


def test_entries_without_a_string_name_are_ignored():
    tools = [{"name": "fetch"}, {"name": 3}, {"description": "no name"}, "fetch"]
    assert _order("fetch it", tools) == ["fetch"]


_CHILD = """
from nodus_agent import LocalPlanner
tools = [{"name": n} for n in ("fetch", "analyze", "report", "notify", "archive")]
plan = LocalPlanner().plan("fetch, analyze, report, notify and archive", tools, {})
print(",".join(s["tool"] for s in plan["steps"]))
"""


def test_the_order_is_the_same_in_every_process():
    # String hashing is randomised per process; PYTHONHASHSEED pins it, so
    # different seeds stand in for different processes. Through 0.2.0 the
    # order changed with the seed.
    orders = set()
    for seed in ("0", "1", "2", "3", "4", "5"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        out = subprocess.run([sys.executable, "-c", _CHILD], env=env,
                             capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, out.stderr
        orders.add(out.stdout.strip())
    assert orders == {"fetch,analyze,report,notify,archive"}
