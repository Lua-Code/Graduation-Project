import ast
from pathlib import Path

import pytest

from drsim.ai.recommendations.lifecycle import (
    ALLOWED_TRANSITIONS,
    FINAL_STATES,
    ApprovalMode,
    InvalidTransitionError,
    LifecycleState,
    RecommendationLifecycle,
    find_problem,
)
from drsim.ai.strategies.base import IncidentView, UnitView, VictimView
from drsim.shared.enums import IncidentStatus, UnitStatus, UnitType
from drsim.shared.schemas import Recommendation, RecommendedAssignment


class FakeContext:
    """Read-only test context. `feasible` is the set of (unit, incident) pairs allowed now."""

    def __init__(self, tick: int = 3, feasible: set[tuple[str, str]] | None = None) -> None:
        self._tick = tick
        self.feasible = feasible if feasible is not None else {("R1", "I1"), ("R2", "I2")}

    @property
    def run_id(self) -> str:
        return "RUN1"

    @property
    def tick(self) -> int:
        return self._tick

    def get_units(self) -> tuple[UnitView, ...]:
        return (
            UnitView("R1", "N1", UnitStatus.AVAILABLE, UnitType.AMBULANCE),
            UnitView("R2", "N2", UnitStatus.AVAILABLE, UnitType.AMBULANCE),
        )

    def get_incidents(self) -> tuple[IncidentView, ...]:
        return (
            IncidentView("I1", "N3", 5, IncidentStatus.OPEN, 0, UnitType.AMBULANCE),
            IncidentView("I2", "N4", 3, IncidentStatus.OPEN, 1, UnitType.AMBULANCE),
        )

    def get_victims(self) -> tuple[VictimView, ...]:
        return ()

    def get_travel_ticks(self, start_node_id: str, end_node_id: str) -> int | None:
        return 4

    def is_assignment_feasible(self, unit_id: str, incident_id: str) -> bool:
        return (unit_id, incident_id) in self.feasible


class FakeApplier:
    """Stands in for the simulation's command path. Records what it was given."""

    def __init__(self, accept: bool = True) -> None:
        self.accept = accept
        self.applied: list[str] = []

    def __call__(self, recommendation: Recommendation) -> bool:
        self.applied.append(recommendation.recommendationId)
        return self.accept


def make_rec(
    recommendation_id: str,
    pairs: tuple[tuple[str, str], ...] = (("R1", "I1"),),
    tick: int = 3,
    expires: int | None = None,
    run_id: str = "RUN1",
) -> Recommendation:
    return Recommendation(
        recommendationId=recommendation_id,
        runId=run_id,
        strategyId="heuristic",
        createdAtTick=tick,
        expiresAtTick=expires,
        assignments=tuple(RecommendedAssignment(unitId=u, incidentId=i) for u, i in pairs),
    )


def states(item) -> list[LifecycleState]:
    return [change.to_state for change in item.history]


# ---------- states ----------
def test_has_all_seven_states():
    assert {s.value for s in LifecycleState} == {
        "proposed",
        "pendingApproval",
        "approved",
        "rejected",
        "applied",
        "superseded",
        "expired",
    }


def test_final_states_have_no_way_out():
    assert FINAL_STATES == {
        LifecycleState.REJECTED,
        LifecycleState.APPLIED,
        LifecycleState.SUPERSEDED,
        LifecycleState.EXPIRED,
    }
    assert set(ALLOWED_TRANSITIONS) == set(LifecycleState)


# ---------- interactive: approval queue ----------
def test_interactive_submit_goes_to_approval_queue():
    lifecycle = RecommendationLifecycle(FakeApplier())
    item = lifecycle.submit(make_rec("A"), FakeContext())

    assert item.state is LifecycleState.PENDING_APPROVAL
    assert states(item) == [LifecycleState.PROPOSED, LifecycleState.PENDING_APPROVAL]
    assert lifecycle.approval_queue() == (item,)


def test_interactive_submit_does_not_apply():
    applier = FakeApplier()
    RecommendationLifecycle(applier).submit(make_rec("A"), FakeContext())
    assert applier.applied == []


def test_duplicate_submit_is_refused():
    lifecycle = RecommendationLifecycle(FakeApplier())
    lifecycle.submit(make_rec("A"), FakeContext())
    with pytest.raises(ValueError):
        lifecycle.submit(make_rec("A"), FakeContext())


# ---------- approve / reject are recorded ----------
def test_approve_is_recorded_and_leaves_queue():
    lifecycle = RecommendationLifecycle(FakeApplier())
    lifecycle.submit(make_rec("A"), FakeContext())

    item = lifecycle.approve("A", tick=4, actor="op-1", note="looks good")

    assert item.state is LifecycleState.APPROVED
    assert item.decision is not None
    assert item.decision.approved is True
    assert (item.decision.actor, item.decision.tick, item.decision.note) == (
        "op-1",
        4,
        "looks good",
    )
    assert lifecycle.approval_queue() == ()


def test_reject_is_recorded_and_never_applied():
    applier = FakeApplier()
    lifecycle = RecommendationLifecycle(applier)
    lifecycle.submit(make_rec("A"), FakeContext())

    item = lifecycle.reject("A", tick=4, actor="op-1", note="road looks bad")
    lifecycle.apply_approved(FakeContext(tick=5))

    assert item.state is LifecycleState.REJECTED
    assert item.decision is not None and item.decision.approved is False
    assert item.decision.note == "road looks bad"
    assert applier.applied == []


def test_cannot_approve_twice_or_after_reject():
    lifecycle = RecommendationLifecycle(FakeApplier())
    lifecycle.submit(make_rec("A"), FakeContext())
    lifecycle.submit(make_rec("B", (("R2", "I2"),)), FakeContext())  # supersedes A
    lifecycle.reject("B", tick=4)

    with pytest.raises(InvalidTransitionError):
        lifecycle.approve("A", tick=4)
    with pytest.raises(InvalidTransitionError):
        lifecycle.approve("B", tick=4)


def test_unknown_id_raises_key_error():
    with pytest.raises(KeyError):
        RecommendationLifecycle(FakeApplier()).approve("missing", tick=1)


def test_cannot_apply_before_approval():
    lifecycle = RecommendationLifecycle(FakeApplier())
    lifecycle.submit(make_rec("A"), FakeContext())
    with pytest.raises(InvalidTransitionError):
        lifecycle.apply("A", FakeContext())


# ---------- revalidation before applying ----------
def test_approved_and_still_valid_is_applied():
    applier = FakeApplier()
    lifecycle = RecommendationLifecycle(applier)
    lifecycle.submit(make_rec("A"), FakeContext())
    lifecycle.approve("A", tick=4)

    item = lifecycle.apply("A", FakeContext(tick=5))

    assert item.state is LifecycleState.APPLIED
    assert applier.applied == ["A"]
    assert states(item)[-2:] == [LifecycleState.APPROVED, LifecycleState.APPLIED]


def test_stale_approval_is_superseded_not_applied():
    applier = FakeApplier()
    lifecycle = RecommendationLifecycle(applier)
    lifecycle.submit(make_rec("A"), FakeContext())
    lifecycle.approve("A", tick=4)

    # by tick 5 R1 can no longer reach I1
    item = lifecycle.apply("A", FakeContext(tick=5, feasible=set()))

    assert item.state is LifecycleState.SUPERSEDED
    assert item.reason is not None and "R1" in item.reason and "I1" in item.reason
    assert applier.applied == []


def test_approval_past_expiry_is_expired_not_applied():
    applier = FakeApplier()
    lifecycle = RecommendationLifecycle(applier)
    lifecycle.submit(make_rec("A", expires=6), FakeContext())
    lifecycle.approve("A", tick=4)

    item = lifecycle.apply("A", FakeContext(tick=6))

    assert item.state is LifecycleState.EXPIRED
    assert item.reason is not None and "6" in item.reason
    assert applier.applied == []


def test_command_path_refusal_is_superseded_with_reason():
    lifecycle = RecommendationLifecycle(FakeApplier(accept=False))
    lifecycle.submit(make_rec("A"), FakeContext())
    lifecycle.approve("A", tick=4)

    item = lifecycle.apply("A", FakeContext(tick=5))

    assert item.state is LifecycleState.SUPERSEDED
    assert item.reason == "refused when applying"


def test_apply_approved_handles_each_in_order():
    applier = FakeApplier()
    lifecycle = RecommendationLifecycle(applier)
    lifecycle.submit(make_rec("A"), FakeContext())
    lifecycle.approve("A", tick=3)
    lifecycle.submit(make_rec("B", (("R2", "I2"),)), FakeContext())
    lifecycle.approve("B", tick=3)

    handled = lifecycle.apply_approved(FakeContext(tick=4, feasible={("R2", "I2")}))

    assert [i.recommendation_id for i in handled] == ["A", "B"]
    assert lifecycle.get("A").state is LifecycleState.SUPERSEDED
    assert lifecycle.get("B").state is LifecycleState.APPLIED
    assert applier.applied == ["B"]


def test_find_problem_checks_run_and_duplicate_units():
    context = FakeContext(feasible={("R1", "I1"), ("R1", "I2")})
    assert find_problem(make_rec("A"), context) is None
    assert find_problem(make_rec("A", run_id="OTHER"), context) is not None
    assert find_problem(make_rec("A", (("R1", "I1"), ("R1", "I2"))), context) is not None


# ---------- superseding by a newer plan ----------
def test_newer_plan_supersedes_pending_and_removes_it_from_queue():
    lifecycle = RecommendationLifecycle(FakeApplier())
    old = lifecycle.submit(make_rec("A"), FakeContext(tick=3))
    new = lifecycle.submit(make_rec("B", tick=4), FakeContext(tick=4))

    assert old.state is LifecycleState.SUPERSEDED
    assert old.reason is not None and "B" in old.reason
    assert lifecycle.approval_queue() == (new,)


def test_newer_plan_does_not_touch_finished_ones():
    lifecycle = RecommendationLifecycle(FakeApplier())
    lifecycle.submit(make_rec("A"), FakeContext())
    lifecycle.reject("A", tick=3)
    lifecycle.submit(make_rec("B"), FakeContext())

    assert lifecycle.get("A").state is LifecycleState.REJECTED


# ---------- expiry ----------
def test_expire_due_marks_waiting_items_expired():
    lifecycle = RecommendationLifecycle(FakeApplier())
    item = lifecycle.submit(make_rec("A", expires=5), FakeContext(tick=3))

    assert lifecycle.expire_due(4) == ()
    assert lifecycle.expire_due(5) == (item,)
    assert item.state is LifecycleState.EXPIRED
    assert lifecycle.approval_queue() == ()


def test_already_expired_on_submit_never_reaches_queue():
    lifecycle = RecommendationLifecycle(FakeApplier())
    item = lifecycle.submit(make_rec("A", tick=1, expires=2), FakeContext(tick=3))

    assert item.state is LifecycleState.EXPIRED
    assert lifecycle.approval_queue() == ()


# ---------- batch mode ----------
def test_batch_mode_skips_queue_and_applies():
    applier = FakeApplier()
    lifecycle = RecommendationLifecycle(applier, mode=ApprovalMode.BATCH)

    item = lifecycle.submit(make_rec("A"), FakeContext())

    assert item.state is LifecycleState.APPLIED
    assert states(item) == [
        LifecycleState.PROPOSED,
        LifecycleState.APPROVED,
        LifecycleState.APPLIED,
    ]
    assert item.decision is not None and item.decision.actor == "batch"
    assert lifecycle.approval_queue() == ()
    assert applier.applied == ["A"]


def test_batch_mode_uses_same_validation():
    applier = FakeApplier()
    lifecycle = RecommendationLifecycle(applier, mode=ApprovalMode.BATCH)

    item = lifecycle.submit(make_rec("A"), FakeContext(feasible=set()))

    assert item.state is LifecycleState.SUPERSEDED
    assert applier.applied == []


# ---------- boundaries ----------
def test_lifecycle_does_not_import_simulation():
    path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "drsim"
        / "ai"
        / "recommendations"
        / "lifecycle.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    assert not any(name.startswith("drsim.simulation") for name in imported)
