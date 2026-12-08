from dataclasses import replace

from drsim.shared.enums import (
    AssignmentStatus,
    EventType,
    FacilityType,
    RescueTaskStatus,
    UnitStatus,
    UnitType,
    VictimStatus,
)
from drsim.shared.schemas import Scalar
from drsim.simulation.entities.incident_models import (
    DomainEvent,
    InvalidTransitionError,
    TaskStage,
    TransportRequest,
    TransportRequestStatus,
    VictimAssignment,
)
from drsim.simulation.entities.incident_workflow import (
    advance_rescue,
    complete_transport,
    start_transport,
)
from drsim.simulation.state import SimulationState


def _record(state: SimulationState, event: EventType, entity_id: str, **data: Scalar) -> None:
    state.events.append((state.tick, DomainEvent(event, entity_id, data)))


def _record_assignment(
    state: SimulationState,
    assignment: VictimAssignment,
    status: AssignmentStatus,
    *,
    reason: str | None = None,
) -> None:
    _record(
        state,
        EventType.ASSIGNMENT_CHANGED,
        assignment.victim_id,
        incidentId=assignment.incident_id,
        unitId=assignment.unit_id,
        stage=assignment.stage.value,
        status=status.value,
        reason=reason,
    )


def assign_work(state: SimulationState, victim_id: str, unit_id: str, stage: TaskStage) -> None:
    """Apply a victim-specific assignment after dispatch has checked route feasibility."""
    victim = state.victims[victim_id]
    unit = state.units[unit_id]
    request = state.transport_requests.get(victim_id)
    if stage == TaskStage.RESCUE:
        eligible = victim.status == VictimStatus.TRAPPED and unit.type == UnitType.RESCUE
    else:
        eligible = (
            victim.status == VictimStatus.AWAITING_TRANSPORT
            and unit.type == UnitType.AMBULANCE
            and request is not None
            and request.status == TransportRequestStatus.PENDING
        )
    if (
        not eligible
        or victim_id in state.assignments
        or unit.status != UnitStatus.AVAILABLE
        or unit.assigned_incident_id is not None
    ):
        raise InvalidTransitionError(victim_id, victim.status, f"assign {stage.value}")

    assignment = VictimAssignment(unit_id, victim_id, victim.incident_id, stage)
    state.assignments[victim_id] = assignment
    state.units[unit_id] = replace(
        unit, status=UnitStatus.EN_ROUTE, assigned_incident_id=victim.incident_id
    )
    if stage == TaskStage.RESCUE:
        state.rescue_tasks[victim_id] = RescueTaskStatus.ASSIGNED
    else:
        assert request is not None  # Eligibility requires a pending request.
        state.transport_requests[victim_id] = replace(
            request, status=TransportRequestStatus.ASSIGNED
        )
    _record_assignment(state, assignment, AssignmentStatus.ACTIVE)


def _release_assignment(
    state: SimulationState,
    victim_id: str,
    status: AssignmentStatus,
    *,
    reason: str | None = None,
) -> None:
    assignment = state.assignments.pop(victim_id)
    unit = state.units[assignment.unit_id]
    state.units[unit.id] = replace(unit, status=UnitStatus.AVAILABLE, assigned_incident_id=None)
    _record_assignment(state, assignment, status, reason=reason)
    _record(
        state,
        EventType.UNIT_STATUS_CHANGED,
        unit.id,
        victimId=victim_id,
        previousStatus=unit.status.value,
        status=UnitStatus.AVAILABLE.value,
        nodeId=unit.node_id,
        reason=reason,
    )


def mark_rescue_arrived(state: SimulationState, victim_id: str) -> None:
    victim = state.victims[victim_id]
    assignment = state.assignments.get(victim_id)
    if (
        victim.status != VictimStatus.TRAPPED
        or assignment is None
        or assignment.stage != TaskStage.RESCUE
        or state.rescue_tasks.get(victim_id) != RescueTaskStatus.ASSIGNED
    ):
        raise InvalidTransitionError(victim_id, victim.status, "mark rescue arrival")
    unit = state.units[assignment.unit_id]
    if unit.node_id != state.incidents[victim.incident_id].node_id:
        raise InvalidTransitionError(
            victim_id, victim.status, "mark rescue arrival away from incident"
        )
    state.units[unit.id] = replace(unit, status=UnitStatus.ON_SCENE)
    state.rescue_tasks[victim_id] = RescueTaskStatus.ARRIVED
    _record(
        state, EventType.RESCUE_ARRIVED, victim_id, incidentId=victim.incident_id, unitId=unit.id
    )


def start_rescue_work(state: SimulationState, victim_id: str) -> None:
    victim = state.victims[victim_id]
    assignment = state.assignments.get(victim_id)
    if (
        victim.status != VictimStatus.TRAPPED
        or assignment is None
        or assignment.stage != TaskStage.RESCUE
        or state.rescue_tasks.get(victim_id) != RescueTaskStatus.ARRIVED
    ):
        raise InvalidTransitionError(victim_id, victim.status, "start rescue work")
    state.rescue_tasks[victim_id] = RescueTaskStatus.IN_PROGRESS
    _record(
        state,
        EventType.RESCUE_STARTED,
        victim_id,
        incidentId=victim.incident_id,
        unitId=assignment.unit_id,
    )


def ensure_transport_request(state: SimulationState, victim_id: str) -> None:
    """Handle rescue completion once, including replay after assignment or cancellation."""
    victim = state.victims[victim_id]
    if victim_id in state.transport_requests or victim.status != VictimStatus.AWAITING_TRANSPORT:
        return
    request = TransportRequest(victim_id, victim.incident_id, state.tick)
    state.transport_requests[victim_id] = request
    _record(
        state,
        EventType.TRANSPORT_REQUESTED,
        victim_id,
        incidentId=victim.incident_id,
        requestId=request.request_id,
    )


def update_workflows(state: SimulationState) -> None:
    """Recognize arrival after movement and advance assigned rescue work in victim ID order."""
    for victim_id, assignment in sorted(state.assignments.items()):
        if assignment.stage != TaskStage.RESCUE:
            continue
        victim = state.victims[victim_id]
        unit = state.units[assignment.unit_id]
        if unit.node_id != state.incidents[victim.incident_id].node_id:
            continue
        if state.rescue_tasks[victim_id] == RescueTaskStatus.ASSIGNED:
            mark_rescue_arrived(state, victim_id)
        if state.rescue_tasks[victim_id] == RescueTaskStatus.ARRIVED:
            start_rescue_work(state, victim_id)

        transition = advance_rescue(victim, True, state.rules)
        state.victims[victim_id] = transition.victim
        for event in transition.events:
            if event.type == EventType.TRANSPORT_REQUESTED:
                ensure_transport_request(state, victim_id)
            else:
                state.events.append((state.tick, event))
        if transition.victim.status == VictimStatus.AWAITING_TRANSPORT:
            state.rescue_tasks[victim_id] = RescueTaskStatus.COMPLETED
            _release_assignment(state, victim_id, AssignmentStatus.COMPLETED)


def pick_up_victim(state: SimulationState, victim_id: str, hospital_id: str) -> None:
    """Start separately assigned transport when the ambulance reaches the incident."""
    victim = state.victims[victim_id]
    assignment = state.assignments.get(victim_id)
    hospital = state.facilities.get(hospital_id)
    if (
        assignment is None
        or assignment.stage != TaskStage.TRANSPORT
        or hospital is None
        or hospital.facilityType != FacilityType.HOSPITAL
    ):
        raise InvalidTransitionError(victim_id, victim.status, "pick up victim for transport")
    unit = state.units[assignment.unit_id]
    if unit.node_id != state.incidents[victim.incident_id].node_id:
        raise InvalidTransitionError(victim_id, victim.status, "pick up victim away from incident")

    state.victims[victim_id] = start_transport(victim, hospital_id).victim
    state.units[unit.id] = replace(unit, status=UnitStatus.TRANSPORTING)


def deliver_victim(state: SimulationState, victim_id: str) -> None:
    """Finish transport when the ambulance reaches the victim's destination."""
    victim = state.victims[victim_id]
    assignment = state.assignments.get(victim_id)
    hospital = state.facilities.get(victim.destination_hospital_id or "")
    if (
        assignment is None
        or assignment.stage != TaskStage.TRANSPORT
        or hospital is None
        or state.units[assignment.unit_id].node_id != hospital.nodeId
    ):
        raise InvalidTransitionError(victim_id, victim.status, "deliver victim at destination")

    transition = complete_transport(victim)
    state.victims[victim_id] = transition.victim
    request = state.transport_requests[victim_id]
    state.transport_requests[victim_id] = replace(request, status=TransportRequestStatus.COMPLETED)
    state.events.extend((state.tick, event) for event in transition.events)
    _release_assignment(state, victim_id, AssignmentStatus.COMPLETED)


def cancel_deceased_work(state: SimulationState, victim_id: str) -> None:
    """Close a deceased victim's work after the health phase records their death."""
    victim = state.victims[victim_id]
    if victim.status != VictimStatus.DEAD:
        raise InvalidTransitionError(victim_id, victim.status, "cancel work after death")
    task = state.rescue_tasks.get(victim_id)
    if task in (
        RescueTaskStatus.PENDING,
        RescueTaskStatus.ASSIGNED,
        RescueTaskStatus.ARRIVED,
        RescueTaskStatus.IN_PROGRESS,
    ):
        state.rescue_tasks[victim_id] = RescueTaskStatus.CANCELLED
    if victim_id in state.assignments:
        _release_assignment(state, victim_id, AssignmentStatus.CANCELLED, reason="victim_died")

    request = state.transport_requests.get(victim_id)
    if request is not None and request.status in (
        TransportRequestStatus.PENDING,
        TransportRequestStatus.ASSIGNED,
    ):
        state.transport_requests[victim_id] = replace(
            request, status=TransportRequestStatus.CANCELLED
        )
        _record(
            state,
            EventType.TRANSPORT_REQUEST_CANCELLED,
            victim_id,
            incidentId=request.incident_id,
            requestId=request.request_id,
            reason="victim_died",
        )
