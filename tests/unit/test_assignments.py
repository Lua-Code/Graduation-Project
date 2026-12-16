from dataclasses import replace

import pytest

from drsim.shared.enums import (
    AssignmentStatus,
    EdgeState,
    ErrorCode,
    UnitCapability,
    UnitStatus,
    VictimStatus,
)
from drsim.shared.schemas import AssignmentPayload
from drsim.simulation.commands.assignments import AssignmentTarget, validate_assignment
from drsim.simulation.engine.assignments import apply_assignment, finish_assignment
from drsim.simulation.entities.assignments import Assignment, AssignmentTask
from drsim.simulation.entities.incident_models import DEFAULT_RULES
from drsim.simulation.entities.incident_workflow import (
    advance_rescue,
    complete_transport,
    start_transport,
)
from tests.unit.test_state_init import _state

RESCUE = AssignmentPayload(unitId="unit-004", incidentId="inc-001")
TRANSPORT = AssignmentPayload(unitId="unit-001", incidentId="inc-001")
VICTIM_ID = "inc-001-v001"


def test_rescue_and_transport_are_separate_assignments_with_retained_history():
    state = _state()
    assert validate_assignment(state, RESCUE) == AssignmentTarget(VICTIM_ID, AssignmentTask.RESCUE)
    rescue = apply_assignment(state, "rescue", RESCUE)
    assert isinstance(rescue, Assignment)
    assert rescue.status == AssignmentStatus.ACTIVE
    assert rescue.assigned_tick == 0
    assert state.units[rescue.unit_id].status == UnitStatus.EN_ROUTE
    assert state.units[rescue.unit_id].assigned_incident_id == rescue.incident_id

    state.units[rescue.unit_id] = state.units[rescue.unit_id].transition(
        UnitStatus.ON_SCENE, tick=state.tick
    )
    victim = state.victims[VICTIM_ID]
    victim = replace(victim, rescue_progress_ticks=DEFAULT_RULES.rescue_duration_ticks - 1)
    state.victims[VICTIM_ID] = advance_rescue(victim, True, DEFAULT_RULES).victim
    state.tick = 2
    completed_rescue = finish_assignment(state, "rescue", AssignmentStatus.COMPLETED)
    assert completed_rescue.ended_tick == 2
    assert state.units[rescue.unit_id].is_available(state.tick)

    transport = apply_assignment(state, "transport", TRANSPORT)
    assert isinstance(transport, Assignment)
    assert transport.task == AssignmentTask.TRANSPORT
    assert transport.victim_id == rescue.victim_id
    on_scene = state.units[transport.unit_id].transition(UnitStatus.ON_SCENE, tick=state.tick)
    state.units[transport.unit_id] = on_scene.transition(UnitStatus.TRANSPORTING, tick=state.tick)
    victim = start_transport(state.victims[VICTIM_ID], "hospital").victim
    state.victims[VICTIM_ID] = complete_transport(victim).victim
    state.tick = 3
    completed_transport = finish_assignment(state, "transport", AssignmentStatus.COMPLETED)

    assert state.assignments == {"rescue": completed_rescue, "transport": completed_transport}
    assert completed_transport.ended_tick == 3
    assert state.units[transport.unit_id].is_available(state.tick)


@pytest.mark.parametrize("outcome", [AssignmentStatus.CANCELLED, AssignmentStatus.FAILED])
def test_release_retains_terminal_record_and_allows_new_assignment(outcome):
    state = _state()
    assert isinstance(apply_assignment(state, "first", RESCUE), Assignment)
    released = finish_assignment(state, "first", outcome)
    assert released.status == outcome
    assert state.units[RESCUE.unitId].is_available(state.tick)
    assert isinstance(apply_assignment(state, "retry", RESCUE), Assignment)
    assert state.assignments["first"] == released


def test_premature_completion_and_duplicate_id_leave_run_unchanged():
    state = _state()
    assert isinstance(apply_assignment(state, "existing", RESCUE), Assignment)
    before = (state.units.copy(), state.assignments.copy())

    with pytest.raises(ValueError, match="workflow stage is incomplete"):
        finish_assignment(state, "existing", AssignmentStatus.COMPLETED)
    assert apply_assignment(state, "existing", RESCUE) == ErrorCode.ASSIGNMENT_CONFLICT
    assert (state.units, state.assignments) == before

    finish_assignment(state, "existing", AssignmentStatus.CANCELLED)
    with pytest.raises(ValueError, match="Invalid assignment transition"):
        finish_assignment(state, "existing", AssignmentStatus.FAILED)


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        (AssignmentPayload(unitId="unknown", incidentId="unknown"), ErrorCode.UNIT_NOT_FOUND),
        (
            AssignmentPayload(unitId=RESCUE.unitId, incidentId="unknown"),
            ErrorCode.INCIDENT_NOT_FOUND,
        ),
        (TRANSPORT, ErrorCode.CAPABILITY_MISMATCH),
    ],
)
def test_invalid_assignment_requests(payload, reason):
    assert validate_assignment(_state(), payload) == reason


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (VictimStatus.IN_TRANSIT, ErrorCode.INVALID_STATE_TRANSITION),
        (VictimStatus.AT_HOSPITAL, ErrorCode.INCIDENT_RESOLVED),
        (VictimStatus.DEAD, ErrorCode.INCIDENT_RESOLVED),
    ],
)
def test_victim_workflow_blocks_non_actionable_assignments(status, reason):
    state = _state()
    state.victims[VICTIM_ID] = replace(state.victims[VICTIM_ID], status=status)
    assert validate_assignment(state, RESCUE) == reason


def test_multi_victim_request_requires_a_separate_selection_contract():
    state = _state()
    incident = state.incidents[RESCUE.incidentId]
    state.incidents[RESCUE.incidentId] = replace(incident, victim_ids=(VICTIM_ID, "other-victim"))
    assert validate_assignment(state, RESCUE) == ErrorCode.INVALID_PAYLOAD


def test_availability_is_checked_before_capability_and_route():
    state = _state()
    unit = state.units[RESCUE.unitId]
    state.units[unit.id] = replace(unit, available_from_tick=1, capabilities=())
    assert validate_assignment(state, RESCUE) == ErrorCode.UNIT_UNAVAILABLE


def test_active_assignment_conflicts_with_same_unit_or_same_victim():
    state = _state()
    second_rescue = state.units["unit-003"]
    state.units[second_rescue.id] = replace(second_rescue, capabilities=(UnitCapability.RESCUE,))
    apply_assignment(state, "first", RESCUE)
    assert validate_assignment(state, RESCUE.model_copy(update={"incidentId": "inc-002"})) == (
        ErrorCode.ASSIGNMENT_CONFLICT
    )
    assert (
        validate_assignment(state, RESCUE.model_copy(update={"unitId": second_rescue.id}))
        == ErrorCode.ASSIGNMENT_CONFLICT
    )


def test_read_only_preview_is_revalidated_when_roads_close():
    state = _state()
    before = (state.units.copy(), state.assignments.copy(), state.command_queue.copy())
    assert isinstance(validate_assignment(state, RESCUE), AssignmentTarget)
    assert (state.units, state.assignments, state.command_queue) == before

    state.tick += 1
    state.edge_states = dict.fromkeys(state.edge_states, EdgeState.BLOCKED)
    assert apply_assignment(state, "stale-preview", RESCUE) == ErrorCode.ROUTE_INFEASIBLE
    assert (state.units, state.assignments, state.command_queue) == before
