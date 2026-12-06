"""PlannerBackend protocol, LocalPlanner, and LLMPlanner."""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

try:
    from typing import Protocol, runtime_checkable
except ImportError:
    from typing_extensions import Protocol, runtime_checkable  # type: ignore[assignment]


@runtime_checkable
class PlannerBackend(Protocol):
    """Protocol for agent planning backends."""

    def plan(
        self,
        objective: str,
        tools: list[dict[str, Any]],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        """Generate an execution plan.

        Args:
            objective: The agent's goal.
            tools:     Available tools (list of {name, description, input_schema}).
            context:   Execution context (user_id, trace_id, memory, etc.).

        Returns:
            A plan dict: ``{"steps": [{"tool": str, "args": dict}, ...], ...}``.
        """
        ...


class LocalPlanner:
    """Heuristic planner that creates a plan without calling any LLM.

    Useful for testing, low-risk automations, and situations where the
    objective maps directly to a known tool.

    Extracts tool names mentioned in the objective and creates one step per tool,
    in the order the objective first mentions them (ties: the order of
    ``tools``). The same objective and tools always give the same plan.
    Falls back to a single generic step when no tools are mentioned.
    """

    def plan(
        self,
        objective: str,
        tools: list[dict[str, Any]],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        # An ordered, de-duplicated list, not a set: set order follows string
        # hashing, which changes from process to process, and so did the order
        # of the steps (#8).
        tool_names = list(dict.fromkeys(
            t["name"] for t in tools
            if isinstance(t, dict) and isinstance(t.get("name"), str)
        ))
        text = objective.lower()
        mentioned = sorted(
            (name for name in tool_names if name.lower() in text),
            key=lambda name: text.find(name.lower()),   # stable: ties keep `tools` order
        )

        steps: list[dict[str, Any]]
        if mentioned:
            steps = [{"tool": name, "args": {}, "description": f"Execute {name}"} for name in mentioned]
        else:
            steps = [{"tool": "noop", "args": {}, "description": objective[:100]}]

        return {
            "objective": objective,
            "steps": steps,
            "planner": "local",
            "risk": "low",
        }


class LLMPlanner:
    """LLM-backed planner using the nodus-llm FailoverClient.

    Args:
        client:          A ``FailoverClient`` (or any object with ``.chat()``).
        system_prompt:   Optional custom system prompt.
        max_steps:       Maximum steps in a plan (default: 10, at least 1). A
                         response with more steps is refused, like any other
                         unusable response, and the planner falls back to
                         ``LocalPlanner``. It is not truncated, since a cut-off
                         plan may stop half-way through a sequence. Through
                         0.2.0 the limit was only asked for in the prompt, and
                         every step the LLM returned ran (#6).
    """

    _DEFAULT_SYSTEM = (
        "You are an AI agent planner. Given an objective and a list of available tools, "
        "produce a JSON execution plan with a 'steps' array. Each step has 'tool', 'args', "
        "and 'description' fields. Respond with JSON only, no prose."
    )

    def __init__(
        self,
        client: Any,
        *,
        system_prompt: Optional[str] = None,
        max_steps: int = 10,
    ) -> None:
        if max_steps < 1:
            raise ValueError(f"max_steps must be at least 1, got {max_steps}")
        self._client = client
        self._system = system_prompt or self._DEFAULT_SYSTEM
        self._max_steps = max_steps

    def _unusable(self, plan: Any) -> Optional[str]:
        """Why a parsed LLM plan can't be run as-is, or None if it can."""
        if not isinstance(plan, dict):
            return "the response is not a JSON object"
        steps = plan.get("steps")
        if not isinstance(steps, list):
            return "'steps' is not a list"
        if len(steps) > self._max_steps:
            return f"{len(steps)} steps, more than max_steps={self._max_steps}"
        for i, step in enumerate(steps):
            if not isinstance(step, dict) or not isinstance(step.get("tool"), str):
                return f"step {i} is not an object with a string 'tool'"
        return None

    def plan(
        self,
        objective: str,
        tools: list[dict[str, Any]],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        import json  # noqa: PLC0415
        tool_list = "\n".join(
            f"- {t.get('name', '?')}: {t.get('description', '')}"
            for t in tools[:20]   # cap tool list to avoid context overflow
        )
        user_message = (
            f"Objective: {objective}\n\n"
            f"Available tools:\n{tool_list}\n\n"
            f"Produce a JSON plan with at most {self._max_steps} steps."
        )
        try:
            raw = self._client.chat(
                [
                    {"role": "system", "content": self._system},
                    {"role": "user", "content": user_message},
                ],
                max_tokens=1024,
            )
            # Extract JSON from the response
            json_match = re.search(r"\{[\s\S]*\}", raw)
            if json_match:
                plan = json.loads(json_match.group())
                problem = self._unusable(plan)
                if problem is None:
                    plan.setdefault("planner", "llm")
                    plan.setdefault("objective", objective)
                    return plan
                logger.warning("[LLMPlanner] plan refused (%s); falling back to LocalPlanner", problem)
        except Exception:
            pass
        # Fallback to local planner on any failure. It is held to max_steps too:
        # LocalPlanner makes one step per tool the objective mentions, so its
        # plan can be longer. Then the plan is LocalPlanner's single no-op step,
        # which calls no tool (#6).
        fallback = LocalPlanner().plan(objective, tools, context)
        if len(fallback["steps"]) > self._max_steps:
            logger.warning(
                "[LLMPlanner] fallback plan has %d steps, more than max_steps=%d; using a no-op plan",
                len(fallback["steps"]), self._max_steps,
            )
            fallback = LocalPlanner().plan(objective, [], context)
        return fallback
