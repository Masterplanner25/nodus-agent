"""AgentExecutor — full agent execution loop."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Iterable, Optional

from . import capability as _capability
from .capability import CapabilityDenied, mint_token, validate_token
from .guardrails import (
    DEFAULT_ALLOWED_RISK_LEVELS,
    DuplicateSubmissionGuard,
    GuardrailViolation,
    check_risk_policy,
    normalise_risk_levels,
)
from .planner import LocalPlanner, PlannerBackend
from .run import AgentRun, AgentRunStore, AgentStatus, InMemoryAgentRunStore

logger = logging.getLogger(__name__)


class AgentExecutor:
    """Full agent execution lifecycle.

    Execution flow:
        1. Validate the run's capability token (``CapabilityDenied`` if it fails)
        2. Plan, offering the planner only the tools the token grants
        3. For each step: refuse a tool the token does not grant, else dispatch
           it via tool_registry
        4. Optionally recall memory and emit events
        5. Mark COMPLETED or FAILED

    **A run can call only the tools its token grants.** ``submit`` mints the
    token from ``granted_tools`` (default: none) with this executor's signing
    key, or validates one the caller minted. ``execute`` validates it again, so
    a token altered in the run store fails the run before anything runs.

    Integrations (tool_registry, memory_store, event_bus) are optional.

    Args:
        planner:          Planning backend.
        tool_registry:    ``ToolRegistry`` from ``nodus-mcp`` (duck-typed).
        run_store:        Persistence for AgentRun state.
        memory_store:     Optional ``MemoryStore`` from ``nodus-memory``.
        event_bus:        Optional ``EventBus`` from ``nodus-events``.
        dedup_guard:      Optional duplicate submission guard.
        signing_key:      Key that mints and validates capability tokens.
                          Defaults to a key generated once per process, so a
                          run stored by one process cannot execute in another
                          unless both executors are given the same key.
        allowed_risk_levels: Plan ``risk`` values this executor runs; any other
                          fails the run before a step runs. Default
                          ``("low", "medium")``. Compared case-insensitively.
                          The risk is **reported by the planner** (a plan with
                          no ``risk`` counts as ``"low"``), so this guardrail is
                          only as strong as the planner's honesty: an LLM
                          planner can label any plan ``"low"``. Through 0.2.0
                          the default could not be changed (#7).
    """

    def __init__(
        self,
        *,
        planner: Optional[PlannerBackend] = None,
        tool_registry: Optional[Any] = None,
        run_store: Optional[AgentRunStore] = None,
        memory_store: Optional[Any] = None,
        event_bus: Optional[Any] = None,
        dedup_guard: Optional[DuplicateSubmissionGuard] = None,
        signing_key: Optional[str] = None,
        allowed_risk_levels: Iterable[str] = DEFAULT_ALLOWED_RISK_LEVELS,
    ) -> None:
        # `approvals=` and `a2a_coordinator=` were accepted here and never read
        # (#2). They are gone, so passing one is a TypeError rather than a
        # guard that looks configured and does nothing.
        self._planner = planner or LocalPlanner()
        self._tools = tool_registry
        self._run_store = run_store if run_store is not None else InMemoryAgentRunStore()
        self._memory = memory_store
        self._events = event_bus
        self._dedup = dedup_guard
        self._signing_key = signing_key if signing_key is not None else _capability._SIGNING_KEY
        self._allowed_risk_levels = normalise_risk_levels(allowed_risk_levels)

    def submit(
        self,
        objective: str,
        user_id: str,
        *,
        granted_tools: Optional[list[str]] = None,
        capability_token: Optional[dict[str, Any]] = None,
        agent_type: str = "default",
        trace_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        auto_approve: bool = False,
    ) -> AgentRun:
        """Create and optionally approve an agent run.

        Args:
            objective:         The agent's goal.
            user_id:           Tenant/owner.
            granted_tools:     Tool names this run may call. The executor mints
                               the run's token with them. Default: none, so the
                               run can plan and finish but call no tool.
            capability_token:  A token the caller minted (``mint_token(...).to_dict()``)
                               with this executor's signing key. The run takes
                               its ``run_id``. Give this or ``granted_tools``,
                               not both.
            agent_type:        Agent variant.
            trace_id:          Distributed trace ID.
            correlation_id:    Chain correlation ID.
            auto_approve:      Skip approval gate (for trusted internal callers).

        Returns:
            Created ``AgentRun`` with status ``pending_approval`` or ``approved``.

        Raises:
            CapabilityDenied: ``capability_token`` does not validate.
            ValueError: Both token and ``granted_tools`` given, or the token's
                run id is already in the store.
            GuardrailViolation: If a duplicate active run exists.
        """
        if capability_token is not None and granted_tools is not None:
            raise ValueError(
                "give granted_tools or capability_token, not both: the token "
                "already says which tools it grants"
            )
        if capability_token is not None:
            run_id = capability_token.get("run_id") if isinstance(capability_token, dict) else None
            verdict = validate_token(
                capability_token, str(run_id), user_id, signing_key=self._signing_key,
            )
            if not verdict["ok"]:
                raise CapabilityDenied(f"capability token refused: {verdict['error']}")
            if self._run_store.get(str(run_id)) is not None:
                raise ValueError(f"a run with id {run_id!r} already exists")

        # Dedup guard
        if self._dedup is not None:
            self._dedup.check(user_id, objective)

        run = AgentRun(
            user_id=user_id,
            objective=objective,
            agent_type=agent_type,
            trace_id=trace_id,
            correlation_id=correlation_id,
        )
        if capability_token is not None:
            run.id = str(capability_token["run_id"])
            run.capability_token = dict(capability_token)
        else:
            run.capability_token = mint_token(
                run.id, user_id,
                agent_type=agent_type,
                granted_tools=list(granted_tools or []),
                signing_key=self._signing_key,
            ).to_dict()
        if auto_approve:
            run.transition(AgentStatus.APPROVED)

        self._run_store.save(run)

        if self._dedup is not None:
            self._dedup.register(user_id, objective, run.id)

        return run

    def approve(self, run_id: str) -> AgentRun:
        """Approve a pending run for execution."""
        run = self._run_store.get(run_id)
        if run is None:
            raise KeyError(f"AgentRun {run_id!r} not found")
        if run.status != AgentStatus.PENDING_APPROVAL:
            raise ValueError(f"Cannot approve run with status={run.status!r}")
        run.transition(AgentStatus.APPROVED)
        self._run_store.save(run)
        return run

    def execute(self, run_id: str) -> dict[str, Any]:
        """Execute an approved run synchronously.

        Returns the run's result dict on success.
        Raises ValueError when the run is not in APPROVED status.
        """
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(self.execute_async(run_id))
        finally:
            loop.close()

    async def execute_async(self, run_id: str) -> dict[str, Any]:
        """Async execution of an approved run."""
        run = self._run_store.get(run_id)
        if run is None:
            raise KeyError(f"AgentRun {run_id!r} not found")
        if run.status != AgentStatus.APPROVED:
            raise ValueError(
                f"Cannot execute run with status={run.status!r} — must be APPROVED"
            )

        # Validated here as well as at submit: the run store is outside this
        # object, and the token is what decides which tools may run.
        verdict = validate_token(
            run.capability_token, run.id, run.user_id, signing_key=self._signing_key,
        )
        if not verdict["ok"]:
            run.error_message = f"capability token refused: {verdict['error']}"
            run.transition(AgentStatus.FAILED)
            self._run_store.save(run)
            self._emit("agent.failed", run)
            if self._dedup is not None:
                self._dedup.release(run.user_id, run.objective)
            raise CapabilityDenied(run.error_message)
        granted = frozenset(verdict["granted_tools"])

        run.transition(AgentStatus.EXECUTING)
        self._run_store.save(run)

        self._emit("agent.started", run)

        try:
            result = await self._run_plan(run, granted)
            run.result = result
            run.transition(AgentStatus.COMPLETED)
            self._run_store.save(run)
            self._emit("agent.completed", run)
            if self._dedup is not None:
                self._dedup.release(run.user_id, run.objective)
            return result
        except Exception as exc:
            logger.warning("[AgentExecutor] run=%s failed: %s", run_id, exc)
            run.error_message = str(exc)
            run.transition(AgentStatus.FAILED)
            self._run_store.save(run)
            self._emit("agent.failed", run)
            if self._dedup is not None:
                self._dedup.release(run.user_id, run.objective)
            raise

    async def _run_plan(self, run: AgentRun, granted: frozenset[str]) -> dict[str, Any]:
        # Gather the tools this run may use: the planner is offered nothing else.
        tools: list[dict[str, Any]] = []
        if self._tools is not None:
            try:
                tools = [
                    {"name": t.name, "description": t.description,
                     "input_schema": t.input_schema}
                    for t in (self._tools.list() if hasattr(self._tools, "list") else [])
                    if t.name in granted
                ]
            except Exception:
                pass

        # Recall memory context
        memory_context: list[dict] = []
        if self._memory is not None:
            try:
                from nodus_memory import recall_async  # noqa: PLC0415
                nodes = await recall_async(run.objective, run.user_id, self._memory, limit=5)
                memory_context = [{"content": n.content, "tags": n.tags} for n in nodes]
            except Exception:
                pass

        # Plan
        context = {
            "run_id": run.id,
            "user_id": run.user_id,
            "agent_type": run.agent_type,
            "trace_id": run.trace_id,
            "memory": memory_context,
        }
        plan = self._planner.plan(run.objective, tools, context)
        run.plan = plan
        run.steps_total = len(plan.get("steps", []))
        self._run_store.save(run)

        # Check risk
        try:
            check_risk_policy(plan, allowed_risk_levels=self._allowed_risk_levels)
        except GuardrailViolation as exc:
            raise RuntimeError(f"Risk policy blocked execution: {exc}") from exc

        # Execute steps
        results: list[dict[str, Any]] = []
        for step in plan.get("steps", []):
            step_result = await self._execute_step(step, run, granted)
            results.append(step_result)
            run.steps_completed += 1
            self._run_store.save(run)

        return {
            "objective": run.objective,
            "plan": plan,
            "step_results": results,
            "steps_completed": run.steps_completed,
        }

    async def _execute_step(
        self,
        step: dict[str, Any],
        run: AgentRun,
        granted: frozenset[str],
    ) -> dict[str, Any]:
        tool_name = step.get("tool", "noop")
        args = step.get("args", {})

        if tool_name == "noop":
            return {"tool": tool_name, "status": "skipped", "result": None}
        # A planner can name a tool it was not offered (an LLM can name
        # anything). That fails the run: nothing else in it is trustworthy.
        if tool_name not in granted:
            raise CapabilityDenied(
                f"step calls tool {tool_name!r}, which this run's token does not grant"
            )
        if self._tools is None:
            return {"tool": tool_name, "status": "skipped", "result": None}

        tool = self._tools.get(tool_name) if hasattr(self._tools, "get") else None
        if tool is None:
            return {"tool": tool_name, "status": "not_found", "result": None}

        try:
            result = tool.handler(args)
            if asyncio.iscoroutine(result):
                result = await result
            return {"tool": tool_name, "status": "success", "result": result}
        except Exception as exc:
            logger.warning("[AgentExecutor] step tool=%s failed: %s", tool_name, exc)
            return {"tool": tool_name, "status": "error", "result": None, "error": str(exc)}

    def _emit(self, event_type: str, run: AgentRun) -> None:
        if self._events is None:
            return
        try:
            self._events.publish(
                event_type,
                correlation_id=run.correlation_id,
                payload={"run_id": run.id, "user_id": run.user_id},
            )
        except Exception:
            pass
