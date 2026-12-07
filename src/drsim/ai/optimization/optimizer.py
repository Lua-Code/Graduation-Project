from typing import Protocol

from drsim.ai.strategies.base import DispatchStrategy, StrategyContext
from drsim.shared.schemas import Recommendation, Scalar


class Optimizer(Protocol):
    """Common interface for any optimizer ."""

    @property
    def optimizer_id(self) -> str:
        """Return the unique name of the optimizer."""
        ...

    @property
    def optimizer_version(self) -> str:
        """Return the version of the optimizer implementation."""
        ...

    @property
    def optimizer_config(self) -> tuple[tuple[str, Scalar], ...]:
        """Return configuration entries in a stable, sorted order."""
        ...

    def optimize(
        self,
        context: StrategyContext,
        baseline: Recommendation | None,
    ) -> Recommendation | None:
        """Return an improved recommendation without modifying simulation state.

        `baseline` is the baseline strategy's answer for the same context (or
        None if it found nothing). It can be used as a starting point. Return
        None to keep the baseline's answer.
        """
        ...


def is_acceptable(recommendation: Recommendation, context: StrategyContext) -> bool:
    """True if an optimizer's answer is safe to hand on.
    """
    if recommendation.runId != context.run_id or recommendation.createdAtTick != context.tick:
        return False

    unit_ids = [assignment.unitId for assignment in recommendation.assignments]
    if len(unit_ids) != len(set(unit_ids)):
        return False

    return all(
        context.is_assignment_feasible(assignment.unitId, assignment.incidentId)
        for assignment in recommendation.assignments
    )


class OptimizedStrategy:
    """A dispatch strategy made of a baseline plus an optional optimizer.

    - No optimizer: behaves exactly like the baseline.
    - With an optimizer: returns the optimizer's answer.
    - If the optimizer returns None, or an answer that fails `is_acceptable`,
      the baseline's answer is returned instead.
    """

    def __init__(self, baseline: DispatchStrategy, optimizer: Optimizer | None = None) -> None:
        self._baseline = baseline
        self._optimizer = optimizer

    @property
    def baseline(self) -> DispatchStrategy:
        return self._baseline

    @property
    def optimizer(self) -> Optimizer | None:
        return self._optimizer

    @property
    def strategy_id(self) -> str:
        if self._optimizer is None:
            return self._baseline.strategy_id
        return f"{self._baseline.strategy_id}+{self._optimizer.optimizer_id}"

    @property
    def strategy_version(self) -> str:
        if self._optimizer is None:
            return self._baseline.strategy_version
        return f"{self._baseline.strategy_version}+{self._optimizer.optimizer_version}"

    @property
    def strategy_config(self) -> tuple[tuple[str, Scalar], ...]:
        if self._optimizer is None:
            return self._baseline.strategy_config
        entries = [(f"baseline.{key}", value) for key, value in self._baseline.strategy_config]
        entries += [(f"optimizer.{key}", value) for key, value in self._optimizer.optimizer_config]
        return tuple(sorted(entries, key=lambda entry: entry[0]))

    def recommend(self, context: StrategyContext) -> Recommendation | None:
        baseline = self._baseline.recommend(context)
        if self._optimizer is None:
            return baseline

        optimized = self._optimizer.optimize(context, baseline)
        if optimized is None or not is_acceptable(optimized, context):
            return baseline
        return optimized
