from dataclasses import dataclass

from drsim.shared.enums import AssignmentStatus, ErrorCode, UnitCapability, VictimStatus
from drsim.shared.schemas import AssignmentPayload
from drsim.simulation.entities.assignments import AssignmentTask
from drsim.simulation.entities.incident_rules import TERMINAL_STATUSES
from drsim.simulation.state import SimulationState
from drsim.simulation.world.graph import RoadGraph, is_reachable

_ASSIGNABLE_STAGES = {
    VictimStatus.TRAPPED: (AssignmentTask.RESCUE, UnitCapability.RESCUE),
    VictimStatus.AWAITING_TRANSPORT: (AssignmentTask.TRANSPORT, UnitCapability.TRANSPORT),
}


@dataclass(frozen=True)
class AssignmentTarget:
    victim_id: str
    task: AssignmentTask


def validate_assignment(
    state: SimulationState, payload: AssignmentPayload
) -> AssignmentTarget | ErrorCode:
    """Return the single-victim task or the first failure, without changing state."""
    unit = state.units.get(payload.unitId)
    if unit is None:
        return ErrorCode.UNIT_NOT_FOUND

    incident = state.incidents.get(payload.incidentId)
    if incident is None:
        return ErrorCode.INCIDENT_NOT_FOUND

    if len(incident.victim_ids) != 1:
        return ErrorCode.INVALID_PAYLOAD
    victim = state.victims.get(incident.victim_ids[0])
    if victim is None or victim.incident_id != incident.incident_id:
        return ErrorCode.INVALID_STATE_TRANSITION
    if victim.status in TERMINAL_STATUSES:
        return ErrorCode.INCIDENT_RESOLVED

    if any(
        assignment.status == AssignmentStatus.ACTIVE
        and (assignment.unit_id == unit.id or assignment.victim_id == victim.victim_id)
        for assignment in state.assignments.values()
    ):
        return ErrorCode.ASSIGNMENT_CONFLICT

    stage = _ASSIGNABLE_STAGES.get(victim.status)
    if stage is None:
        return ErrorCode.INVALID_STATE_TRANSITION
    task, capability = stage

    if not unit.is_available(state.tick):
        return ErrorCode.UNIT_UNAVAILABLE
    if not unit.is_available(state.tick, capability):
        return ErrorCode.CAPABILITY_MISMATCH

    if not is_reachable(
        RoadGraph.from_map(state.map_def),
        state.edge_states,
        unit.node_id,
        incident.node_id,
        state.scenario.tickDurationSeconds,
        degraded_multiplier=state.scenario.degradedTravelMultiplier,
    ):
        return ErrorCode.ROUTE_INFEASIBLE

    return AssignmentTarget(victim.victim_id, task)
