from drsim.shared.schemas import EdgeSummary, SimulationSnapshot, UnitSummary
from drsim.simulation.entities.incident_rules import (
    TERMINAL_STATUSES,
    to_incident_summary,
    to_victim_summary,
)
from drsim.simulation.state import SimulationState


def build_snapshot(state: SimulationState) -> SimulationSnapshot:
    pos = state.node_pos
    active_incidents = {
        assignment.incident_id
        for assignment in state.assignments.values()
        if state.victims[assignment.victim_id].status not in TERMINAL_STATUSES
    }

    return SimulationSnapshot(
        runId=state.run_id,
        tick=state.tick,
        simulationTimeSeconds=state.tick * state.scenario.tickDurationSeconds,
        status=state.status,
        units=tuple(
            UnitSummary(
                unitId=u.id,
                unitType=u.type,
                status=u.status,
                x=pos[u.node_id][0],
                y=pos[u.node_id][1],
                assignedIncidentId=u.assigned_incident_id,
            )
            for u in sorted(state.units.values(), key=lambda u: u.id)
        ),
        incidents=tuple(
            to_incident_summary(
                inc,
                [state.victims[v] for v in inc.victim_ids],
                *pos[inc.node_id],
                inc.incident_id in active_incidents,
                state.rules,
            )
            for inc in (state.incidents[k] for k in sorted(state.incidents))
        ),
        victims=tuple(
            to_victim_summary(state.victims[k], state.rules) for k in sorted(state.victims)
        ),
        edges=tuple(
            EdgeSummary(
                edgeId=edge.edgeId,
                state=state.edge_states.get(edge.edgeId, edge.state),
            )
            for edge in sorted(state.map_def.edges, key=lambda edge: edge.edgeId)
        ),
    )
