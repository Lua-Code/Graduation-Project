from drsim.shared.enums import AssignmentStatus, ErrorCode, UnitStatus, VictimStatus
from drsim.shared.schemas import AssignmentPayload
from drsim.simulation.commands.assignments import validate_assignment
from drsim.simulation.entities.assignments import Assignment, AssignmentTask
from drsim.simulation.state import SimulationState

_COMPLETED_WORKFLOW_STATES = {
    AssignmentTask.RESCUE: VictimStatus.AWAITING_TRANSPORT,
    AssignmentTask.TRANSPORT: VictimStatus.AT_HOSPITAL,
}


def apply_assignment(
    state: SimulationState, assignment_id: str, payload: AssignmentPayload
) -> Assignment | ErrorCode:
    """Revalidate at application time and commit the assignment and dispatch together."""
    if assignment_id in state.assignments:
        return ErrorCode.ASSIGNMENT_CONFLICT
    target = validate_assignment(state, payload)
    if isinstance(target, ErrorCode):
        return target

    assignment = Assignment(
        assignment_id=assignment_id,
        unit_id=payload.unitId,
        incident_id=payload.incidentId,
        victim_id=target.victim_id,
        task=target.task,
        assigned_tick=state.tick,
    )
    unit = state.units[payload.unitId].transition(
        UnitStatus.EN_ROUTE, tick=state.tick, incident_id=payload.incidentId
    )
    state.assignments[assignment_id] = assignment
    state.units[unit.id] = unit
    return assignment


def finish_assignment(
    state: SimulationState, assignment_id: str, status: AssignmentStatus
) -> Assignment:
    """End active work and release the unit while retaining the terminal record."""
    current = state.assignments[assignment_id]
    assignment = current.finish(status, tick=state.tick)
    if (
        status == AssignmentStatus.COMPLETED
        and state.victims[current.victim_id].status != _COMPLETED_WORKFLOW_STATES[current.task]
    ):
        raise ValueError("Assignment workflow stage is incomplete")

    unit = state.units[current.unit_id]
    if unit.assigned_incident_id != current.incident_id:
        raise ValueError("Unit is not attached to this assignment's incident")
    released = unit.transition(UnitStatus.AVAILABLE, tick=state.tick)
    state.assignments[assignment_id] = assignment
    state.units[unit.id] = released
    return assignment
