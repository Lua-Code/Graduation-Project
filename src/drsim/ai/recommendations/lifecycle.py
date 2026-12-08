"""Recommendation lifecycle: operator approval, revalidation and application."""

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from drsim.ai.strategies.base import StrategyContext
from drsim.shared.schemas import Recommendation


class LifecycleState(StrEnum):
    PROPOSED = "proposed"
    PENDING_APPROVAL = "pendingApproval"
    APPROVED = "approved"
    REJECTED = "rejected"
    APPLIED = "applied"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"


class ApprovalMode(StrEnum):
    INTERACTIVE = "interactive"  # an operator approves or rejects each recommendation
    BATCH = "batch"  # no human step: recommendations are approved automatically


# Which state each state may move to. Final states have no way out.
ALLOWED_TRANSITIONS: dict[LifecycleState, frozenset[LifecycleState]] = {
    LifecycleState.PROPOSED: frozenset(
        {
            LifecycleState.PENDING_APPROVAL,
            LifecycleState.APPROVED,
            LifecycleState.SUPERSEDED,
            LifecycleState.EXPIRED,
        }
    ),
    LifecycleState.PENDING_APPROVAL: frozenset(
        {
            LifecycleState.APPROVED,
            LifecycleState.REJECTED,
            LifecycleState.SUPERSEDED,
            LifecycleState.EXPIRED,
        }
    ),
    LifecycleState.APPROVED: frozenset(
        {LifecycleState.APPLIED, LifecycleState.SUPERSEDED, LifecycleState.EXPIRED}
    ),
    LifecycleState.REJECTED: frozenset(),
    LifecycleState.APPLIED: frozenset(),
    LifecycleState.SUPERSEDED: frozenset(),
    LifecycleState.EXPIRED: frozenset(),
}

FINAL_STATES = frozenset(state for state, nxt in ALLOWED_TRANSITIONS.items() if not nxt)
OPEN_STATES = frozenset(LifecycleState) - FINAL_STATES

BATCH_ACTOR = "batch"

# Applies an approved recommendation through the normal command path.
# Returns True if it was applied, False if the command path refused it.
type ApplyFunction = Callable[[Recommendation], bool]


class InvalidTransitionError(ValueError):
    """Raised when a recommendation is asked to move to a state it cannot reach."""


@dataclass(frozen=True)
class StateChange:
    from_state: LifecycleState | None
    to_state: LifecycleState
    tick: int
    reason: str | None = None


@dataclass(frozen=True)
class Decision:
    """An approve or reject action, as recorded for the audit trail."""

    approved: bool
    actor: str
    tick: int
    note: str | None = None


@dataclass
class TrackedRecommendation:
    recommendation: Recommendation
    state: LifecycleState
    history: list[StateChange] = field(default_factory=list)
    decision: Decision | None = None
    reason: str | None = None  # why it ended up superseded / expired

    @property
    def recommendation_id(self) -> str:
        return self.recommendation.recommendationId

    @property
    def is_final(self) -> bool:
        return self.state in FINAL_STATES


def find_problem(recommendation: Recommendation, context: StrategyContext) -> str | None:
    """Check a recommendation against the current state.

    Returns None if it can still be applied, otherwise a short reason.
    """
    if recommendation.runId != context.run_id:
        return f"belongs to run {recommendation.runId}, not {context.run_id}"

    seen_units: set[str] = set()
    for assignment in recommendation.assignments:
        if assignment.unitId in seen_units:
            return f"unit {assignment.unitId} is used more than once"
        seen_units.add(assignment.unitId)
        if not context.is_assignment_feasible(assignment.unitId, assignment.incidentId):
            return (
                f"unit {assignment.unitId} can no longer be sent to "
                f"incident {assignment.incidentId}"
            )
    return None


def is_past_expiry(recommendation: Recommendation, tick: int) -> bool:
    return recommendation.expiresAtTick is not None and tick >= recommendation.expiresAtTick


class RecommendationLifecycle:
    """Keeps track of recommendations from proposal until they are finished.

    - INTERACTIVE mode: new recommendations go to the approval queue and wait
      for `approve` or `reject`.
    - BATCH mode: new recommendations are approved automatically and applied
      straight away, through the same checks and `apply` function.
    - A newer recommendation supersedes older ones that are still waiting.
    - Before applying, every approved recommendation is checked again against
      the current state. If it is no longer possible it is not applied.
    """

    def __init__(self, apply: ApplyFunction, mode: ApprovalMode = ApprovalMode.INTERACTIVE):
        self._apply = apply
        self._mode = mode
        self._tracked: dict[str, TrackedRecommendation] = {}  # insertion order = submit order

    @property
    def mode(self) -> ApprovalMode:
        return self._mode

    def get(self, recommendation_id: str) -> TrackedRecommendation:
        return self._tracked[recommendation_id]

    def all(self) -> tuple[TrackedRecommendation, ...]:
        return tuple(self._tracked.values())

    def approval_queue(self) -> tuple[TrackedRecommendation, ...]:
        """Recommendations waiting for an operator, oldest first."""
        return tuple(
            item for item in self._tracked.values() if item.state is LifecycleState.PENDING_APPROVAL
        )


    def submit(
        self, recommendation: Recommendation, context: StrategyContext
    ) -> TrackedRecommendation:
        """Register a new recommendation from a strategy."""
        recommendation_id = recommendation.recommendationId
        if recommendation_id in self._tracked:
            raise ValueError(f"recommendation {recommendation_id} was already submitted")

        tick = context.tick
        for older in self._tracked.values():
            if older.state in (LifecycleState.PROPOSED, LifecycleState.PENDING_APPROVAL):
                self._move(
                    older,
                    LifecycleState.SUPERSEDED,
                    tick,
                    f"replaced by newer recommendation {recommendation_id}",
                )

        item = TrackedRecommendation(recommendation, LifecycleState.PROPOSED)
        item.history.append(StateChange(None, LifecycleState.PROPOSED, tick))
        self._tracked[recommendation_id] = item

        if is_past_expiry(recommendation, tick):
            self._move(item, LifecycleState.EXPIRED, tick, "already expired when submitted")
            return item

        if self._mode is ApprovalMode.BATCH:
            self._decide(item, approved=True, actor=BATCH_ACTOR, tick=tick, note=None)
            self._apply_one(item, context)
        else:
            self._move(item, LifecycleState.PENDING_APPROVAL, tick)
        return item

    def approve(
        self,
        recommendation_id: str,
        tick: int,
        actor: str = "operator",
        note: str | None = None,
    ) -> TrackedRecommendation:
        item = self._tracked[recommendation_id]
        self._require(item, LifecycleState.PENDING_APPROVAL, "approve")
        self._decide(item, approved=True, actor=actor, tick=tick, note=note)
        return item

    def reject(
        self,
        recommendation_id: str,
        tick: int,
        actor: str = "operator",
        note: str | None = None,
    ) -> TrackedRecommendation:
        item = self._tracked[recommendation_id]
        self._require(item, LifecycleState.PENDING_APPROVAL, "reject")
        self._decide(item, approved=False, actor=actor, tick=tick, note=note)
        return item

    def apply(self, recommendation_id: str, context: StrategyContext) -> TrackedRecommendation:
        """Revalidate one approved recommendation and apply it if still possible."""
        item = self._tracked[recommendation_id]
        self._require(item, LifecycleState.APPROVED, "apply")
        self._apply_one(item, context)
        return item

    def apply_approved(self, context: StrategyContext) -> tuple[TrackedRecommendation, ...]:
        """Apply every approved recommendation, oldest first."""
        approved = [i for i in self._tracked.values() if i.state is LifecycleState.APPROVED]
        for item in approved:
            self._apply_one(item, context)
        return tuple(approved)

    def expire_due(self, tick: int) -> tuple[TrackedRecommendation, ...]:
        """Mark every open recommendation past its expiresAtTick as expired."""
        expired = []
        for item in self._tracked.values():
            if item.state in OPEN_STATES and is_past_expiry(item.recommendation, tick):
                self._move(
                    item,
                    LifecycleState.EXPIRED,
                    tick,
                    f"expired at tick {item.recommendation.expiresAtTick}",
                )
                expired.append(item)
        return tuple(expired)

    # ---------- internals ----------

    def _apply_one(self, item: TrackedRecommendation, context: StrategyContext) -> None:
        """The single application path used by both modes."""
        tick = context.tick
        recommendation = item.recommendation

        if is_past_expiry(recommendation, tick):
            reason = f"expired at tick {recommendation.expiresAtTick} before it was applied"
            self._move(item, LifecycleState.EXPIRED, tick, reason)
            return

        problem = find_problem(recommendation, context)
        if problem is not None:
            self._move(item, LifecycleState.SUPERSEDED, tick, f"no longer valid: {problem}")
            return

        if not self._apply(recommendation):
            self._move(item, LifecycleState.SUPERSEDED, tick, "refused when applying")
            return

        self._move(item, LifecycleState.APPLIED, tick)

    def _decide(
        self,
        item: TrackedRecommendation,
        approved: bool,
        actor: str,
        tick: int,
        note: str | None,
    ) -> None:
        item.decision = Decision(approved=approved, actor=actor, tick=tick, note=note)
        new_state = LifecycleState.APPROVED if approved else LifecycleState.REJECTED
        self._move(item, new_state, tick, note)

    @staticmethod
    def _require(item: TrackedRecommendation, state: LifecycleState, action: str) -> None:
        if item.state is not state:
            raise InvalidTransitionError(
                f"cannot {action} recommendation {item.recommendation_id}: "
                f"it is {item.state.value}, expected {state.value}"
            )

    @staticmethod
    def _move(
        item: TrackedRecommendation,
        new_state: LifecycleState,
        tick: int,
        reason: str | None = None,
    ) -> None:
        if new_state not in ALLOWED_TRANSITIONS[item.state]:
            raise InvalidTransitionError(
                f"recommendation {item.recommendation_id} cannot go from "
                f"{item.state.value} to {new_state.value}"
            )
        item.history.append(StateChange(item.state, new_state, tick, reason))
        item.state = new_state
        if new_state in (LifecycleState.SUPERSEDED, LifecycleState.EXPIRED):
            item.reason = reason
