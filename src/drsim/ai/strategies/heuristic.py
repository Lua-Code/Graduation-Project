from drsim.ai.strategies.base import IncidentView, StrategyContext, UnitView
from drsim.shared.enums import IncidentStatus, UnitStatus
from drsim.shared.schemas import Recommendation, RecommendedAssignment, Scalar

# Incidents that can still receive a unit. RESOLVED and FAILED are finished.
ELIGIBLE_INCIDENT_STATUSES = frozenset({IncidentStatus.OPEN, IncidentStatus.IN_PROGRESS})


def incident_order_key(incident: IncidentView) -> tuple[int, int, str]:
    """Higher priority first, then earlier created_tick, then smaller incident ID."""
    return (-incident.priority, incident.created_tick, incident.incident_id)


def is_eligible_incident(incident: IncidentView) -> bool:
    """True if the incident is still active and needs a new unit now."""
    return incident.status in ELIGIBLE_INCIDENT_STATUSES and incident.required_unit_type is not None


def is_suitable_unit(unit: UnitView, incident: IncidentView) -> bool:
    """True if the unit is free and of the type the incident needs.

    Only AVAILABLE units are considered, so a unit already working on another
    incident is never pulled away (no routine reassignment).
    """
    return unit.status == UnitStatus.AVAILABLE and unit.unit_type == incident.required_unit_type


class NearestSuitableStrategy:
    """Baseline heuristic: serve the most urgent incidents first with the nearest unit.

    Urgency score: `IncidentView.priority`, the simulation's triage score from 1
    (least urgent) to 5 (most urgent). It is the victim's severity (1-3) plus an
    urgency bump from their health state (0-2), taking the highest victim at the
    incident. This strategy does not recompute it.

    For each eligible incident in that order, it picks the available unit of the
    required type with the fewest estimated road travel ticks, skipping units the
    shared feasibility check rejects and units whose route is blocked. Ties go to
    the smaller unit ID. Each unit is used at most once per recommendation.
    """

    @property
    def strategy_id(self) -> str:
        return "nearest_suitable"

    @property
    def strategy_version(self) -> str:
        return "1.1"

    @property
    def strategy_config(self) -> tuple[tuple[str, Scalar], ...]:
        return (
            ("incident_order", "priority_created_tick_id"),
            ("unit_selection", "nearest_available_matching_type"),
        )

    def recommend(self, context: StrategyContext) -> Recommendation | None:
        incidents = sorted(
            (incident for incident in context.get_incidents() if is_eligible_incident(incident)),
            key=incident_order_key,
        )
        units = sorted(context.get_units(), key=lambda unit: unit.unit_id)

        used_unit_ids: set[str] = set()
        assignments: list[RecommendedAssignment] = []
        reasons: list[str] = []

        for incident in incidents:
            best: tuple[int, str] | None = None

            for unit in units:
                if unit.unit_id in used_unit_ids or not is_suitable_unit(unit, incident):
                    continue
                if not context.is_assignment_feasible(unit.unit_id, incident.incident_id):
                    continue

                travel_ticks = context.get_travel_ticks(unit.node_id, incident.node_id)
                if travel_ticks is None:
                    continue

                # Compare travel time, then unit ID for ties.
                candidate = (travel_ticks, unit.unit_id)
                if best is None or candidate < best:
                    best = candidate

            if best is None:
                continue

            ticks, unit_id = best
            used_unit_ids.add(unit_id)
            assignments.append(
                RecommendedAssignment(
                    unitId=unit_id,
                    incidentId=incident.incident_id,
                    estimatedArrivalTicks=ticks,
                )
            )
            reasons.append(
                f"{unit_id} -> {incident.incident_id}: {ticks} ticks "
                f"(priority {incident.priority}, needs {incident.required_unit_type})"
            )

        if not assignments:
            return None

        recommendation = Recommendation(
            recommendationId=f"{context.run_id}:{self.strategy_id}:{context.tick}",
            runId=context.run_id,
            strategyId=self.strategy_id,
            createdAtTick=context.tick,
            assignments=tuple(assignments),
            rationale="Nearest available unit of the needed type, most urgent incident first. "
            + "; ".join(reasons),
        )
        check_recommendation(recommendation, context)
        return recommendation


def check_recommendation(recommendation: Recommendation, context: StrategyContext) -> None:
    """Check the recommendation as a whole against the current context.

    Raises ValueError if a unit or incident appears twice, or if any assignment
    uses an unknown, unavailable or wrong-type unit, an ineligible incident, a
    pair the shared feasibility check rejects, or an unreachable route.
    """
    units = {unit.unit_id: unit for unit in context.get_units()}
    incidents = {incident.incident_id: incident for incident in context.get_incidents()}
    problems: list[str] = []
    seen_units: set[str] = set()
    seen_incidents: set[str] = set()

    for assignment in recommendation.assignments:
        unit_id, incident_id = assignment.unitId, assignment.incidentId
        pair = f"{unit_id} -> {incident_id}"

        if unit_id in seen_units:
            problems.append(f"{unit_id} is assigned more than once")
        if incident_id in seen_incidents:
            problems.append(f"{incident_id} is assigned more than once")
        seen_units.add(unit_id)
        seen_incidents.add(incident_id)

        unit = units.get(unit_id)
        incident = incidents.get(incident_id)
        if unit is None or incident is None:
            problems.append(f"{pair}: unknown unit or incident")
            continue
        if not is_eligible_incident(incident):
            problems.append(f"{pair}: incident does not need a unit")
        elif not is_suitable_unit(unit, incident):
            problems.append(f"{pair}: unit is unavailable or the wrong type")
        if not context.is_assignment_feasible(unit_id, incident_id):
            problems.append(f"{pair}: rejected by the feasibility check")
        if context.get_travel_ticks(unit.node_id, incident.node_id) is None:
            problems.append(f"{pair}: no route")

    if problems:
        raise ValueError("Invalid recommendation: " + "; ".join(problems))
