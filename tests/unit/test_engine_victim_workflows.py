from dataclasses import replace

import pytest

from drsim.shared.enums import (
    EventType,
    FacilityType,
    IncidentStatus,
    RescueTaskStatus,
    UnitStatus,
    UnitType,
    VictimStatus,
)
from drsim.simulation.engine.tick import step
from drsim.simulation.engine.victim_workflows import (
    assign_work,
    deliver_victim,
    ensure_transport_request,
    mark_rescue_arrived,
    pick_up_victim,
    start_rescue_work,
)
from drsim.simulation.entities.incident_models import (
    InvalidTransitionError,
    TaskStage,
    TransportRequestStatus,
)
from drsim.simulation.snapshot import build_snapshot
from tests.unit.test_state_init import _state


@pytest.fixture
def workflow():
    state = _state()
    victim = next(iter(state.victims.values()))
    rescue = next(unit for unit in state.units.values() if unit.type == UnitType.RESCUE)
    ambulance = next(unit for unit in state.units.values() if unit.type == UnitType.AMBULANCE)
    hospital = next(
        facility
        for facility in state.facilities.values()
        if facility.facilityType == FacilityType.HOSPITAL
    )
    return state, victim.victim_id, rescue.id, ambulance.id, hospital


def _scene(state, victim_id):
    return state.incidents[state.victims[victim_id].incident_id].node_id


def _incident_status(state, victim_id):
    incident_id = state.victims[victim_id].incident_id
    return next(i.status for i in build_snapshot(state).incidents if i.incidentId == incident_id)


def _event_types(state):
    return [event.type for _, event in state.events]


def test_rescue_requires_assignment_and_arrival_and_emits_ordered_transitions(workflow):
    state, victim_id, rescue_id, ambulance_id, _ = workflow
    state.rules = replace(state.rules, rescue_duration_ticks=2)
    scene = _scene(state, victim_id)
    elsewhere = next(node for node in state.node_pos if node != scene)
    state.units[rescue_id] = replace(state.units[rescue_id], node_id=elsewhere)

    with pytest.raises(InvalidTransitionError):
        assign_work(state, victim_id, ambulance_id, TaskStage.TRANSPORT)
    with pytest.raises(InvalidTransitionError):
        assign_work(state, victim_id, ambulance_id, TaskStage.RESCUE)
    with pytest.raises(InvalidTransitionError):
        start_rescue_work(state, victim_id)
    assert not state.events

    assign_work(state, victim_id, rescue_id, TaskStage.RESCUE)
    with pytest.raises(InvalidTransitionError):
        mark_rescue_arrived(state, victim_id)
    step(state)
    assert state.rescue_tasks[victim_id] == RescueTaskStatus.ASSIGNED
    assert state.victims[victim_id].rescue_progress_ticks == 0
    assert _incident_status(state, victim_id) == IncidentStatus.IN_PROGRESS

    state.units[rescue_id] = replace(state.units[rescue_id], node_id=scene)
    step(state)
    assert state.rescue_tasks[victim_id] == RescueTaskStatus.IN_PROGRESS
    assert state.victims[victim_id].rescue_progress_ticks == 1
    with pytest.raises(InvalidTransitionError):
        start_rescue_work(state, victim_id)
    step(state)

    assert state.victims[victim_id].status == VictimStatus.AWAITING_TRANSPORT
    assert state.rescue_tasks[victim_id] == RescueTaskStatus.COMPLETED
    assert state.units[rescue_id].status == UnitStatus.AVAILABLE
    assert state.units[ambulance_id].status == UnitStatus.AVAILABLE
    assert victim_id not in state.assignments
    assert [(tick, event.type) for tick, event in state.events if event.entity_id == victim_id][
        :5
    ] == [
        (0, EventType.ASSIGNMENT_CHANGED),
        (1, EventType.RESCUE_ARRIVED),
        (1, EventType.RESCUE_STARTED),
        (2, EventType.RESCUE_COMPLETED),
        (2, EventType.TRANSPORT_REQUESTED),
    ]


def _complete_rescue(state, victim_id, rescue_id):
    state.rules = replace(state.rules, rescue_duration_ticks=1)
    state.units[rescue_id] = replace(state.units[rescue_id], node_id=_scene(state, victim_id))
    assign_work(state, victim_id, rescue_id, TaskStage.RESCUE)
    step(state)


def test_transport_request_is_idempotent_through_pickup_and_delivery(workflow):
    state, victim_id, rescue_id, ambulance_id, hospital = workflow
    _complete_rescue(state, victim_id, rescue_id)
    request = state.transport_requests[victim_id]
    ensure_transport_request(state, victim_id)
    step(state)
    assert request.status == TransportRequestStatus.PENDING
    assert state.transport_requests == {victim_id: request}
    assign_work(state, victim_id, ambulance_id, TaskStage.TRANSPORT)
    ensure_transport_request(state, victim_id)
    assert state.transport_requests[victim_id].status == TransportRequestStatus.ASSIGNED
    assert state.transport_requests[victim_id].request_id == request.request_id
    state.units[ambulance_id] = replace(state.units[ambulance_id], node_id=_scene(state, victim_id))
    pick_up_victim(state, victim_id, hospital.facilityId)
    state.units[ambulance_id] = replace(state.units[ambulance_id], node_id=hospital.nodeId)
    deliver_victim(state, victim_id)
    ensure_transport_request(state, victim_id)
    assert state.transport_requests[victim_id].status == TransportRequestStatus.COMPLETED
    assert _event_types(state).count(EventType.TRANSPORT_REQUESTED) == 1
    assert _incident_status(state, victim_id) == IncidentStatus.RESOLVED


@pytest.mark.parametrize("stage", ["waiting", "en_route", "rescuing", "pending", "transporting"])
def test_death_releases_only_the_victims_work_at_current_node(workflow, stage):
    state, victim_id, rescue_id, ambulance_id, hospital = workflow
    scene = _scene(state, victim_id)
    elsewhere = next(node for node in state.node_pos if node != scene)
    assigned_unit = None
    if stage in ("en_route", "rescuing"):
        assigned_unit = rescue_id
        position = scene if stage == "rescuing" else elsewhere
        state.units[rescue_id] = replace(state.units[rescue_id], node_id=position)
        assign_work(state, victim_id, rescue_id, TaskStage.RESCUE)
    if stage in ("pending", "transporting"):
        _complete_rescue(state, victim_id, rescue_id)
    if stage == "transporting":
        assigned_unit = ambulance_id
        assign_work(state, victim_id, ambulance_id, TaskStage.TRANSPORT)
        state.units[ambulance_id] = replace(state.units[ambulance_id], node_id=scene)
        pick_up_victim(state, victim_id, hospital.facilityId)
        state.units[ambulance_id] = replace(state.units[ambulance_id], node_id=elsewhere)

    victim = state.victims[victim_id]
    sibling_id = f"{victim_id}-sibling"
    state.victims[sibling_id] = replace(victim, victim_id=sibling_id, status=VictimStatus.TRAPPED)
    incident = state.incidents[victim.incident_id]
    state.incidents[incident.incident_id] = replace(
        incident, victim_ids=(*incident.victim_ids, sibling_id)
    )
    state.victims[victim_id] = replace(victim, health=state.rules.death_threshold)
    node = state.units[assigned_unit].node_id if assigned_unit else None
    start = len(state.events)
    step(state)

    assert state.victims[victim_id].status == VictimStatus.DEAD
    assert victim_id not in state.assignments
    assert _incident_status(state, victim_id) == IncidentStatus.OPEN
    event_types = _event_types(state)[start:]
    death_index = event_types.index(EventType.VICTIM_DIED)
    if assigned_unit:
        unit = state.units[assigned_unit]
        assert (unit.status, unit.assigned_incident_id, unit.node_id) == (
            UnitStatus.AVAILABLE,
            None,
            node,
        )
        assert event_types[death_index + 1 : death_index + 3] == [
            EventType.ASSIGNMENT_CHANGED,
            EventType.UNIT_STATUS_CHANGED,
        ]

    if stage in ("pending", "transporting"):
        assert state.transport_requests[victim_id].status == TransportRequestStatus.CANCELLED
        assert event_types.index(EventType.TRANSPORT_REQUEST_CANCELLED) > death_index
    else:
        assert state.rescue_tasks[victim_id] == RescueTaskStatus.CANCELLED
        assert victim_id not in state.transport_requests

    before_replay = dict(state.transport_requests)
    ensure_transport_request(state, victim_id)
    step(state)
    assert state.transport_requests == before_replay
    assert _event_types(state).count(EventType.VICTIM_DIED) == 1
    with pytest.raises(InvalidTransitionError):
        assign_work(state, victim_id, rescue_id, TaskStage.RESCUE)
    with pytest.raises(InvalidTransitionError):
        assign_work(state, victim_id, ambulance_id, TaskStage.TRANSPORT)
