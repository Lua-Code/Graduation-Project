from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from drsim.ai.strategies.base import IncidentView, UnitView
from drsim.ai.strategies.heuristic import NearestSuitableStrategy, check_recommendation
from drsim.shared.enums import IncidentStatus, UnitStatus, UnitType, VictimStatus
from drsim.shared.schemas import Recommendation, RecommendedAssignment
from drsim.simulation.entities.incident_models import DEFAULT_RULES
from drsim.simulation.entities.incident_rules import (
    compute_incident_priority,
    derive_incident_status,
)
from drsim.simulation.state import SimulationState, initialize_state
from drsim.simulation.world.graph import RoadGraph, travel_ticks_matrix
from drsim.simulation.world.loader import load_scenario_with_map

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class FakeContext:
    """Test double for the shared routing and feasibility services."""

    units: tuple[UnitView, ...]
    incidents: tuple[IncidentView, ...]
    travel_times: Mapping[tuple[str, str], int | None]
    allowed_pairs: frozenset[tuple[str, str]]
    run_id: str = "RUN1"
    tick: int = 3

    def get_units(self) -> tuple[UnitView, ...]:
        return self.units

    def get_incidents(self) -> tuple[IncidentView, ...]:
        return self.incidents

    def get_travel_ticks(self, start_node_id: str, end_node_id: str) -> int | None:
        return self.travel_times.get((start_node_id, end_node_id))

    def is_assignment_feasible(self, unit_id: str, incident_id: str) -> bool:
        return (unit_id, incident_id) in self.allowed_pairs


def unit(
    unit_id: str,
    node_id: str,
    status: UnitStatus = UnitStatus.AVAILABLE,
    unit_type: UnitType = UnitType.RESCUE,
) -> UnitView:
    return UnitView(unit_id=unit_id, node_id=node_id, status=status, unit_type=unit_type)


def incident(
    incident_id: str,
    node_id: str,
    priority: int,
    created_tick: int = 0,
    status: IncidentStatus = IncidentStatus.OPEN,
    required_unit_type: UnitType | None = UnitType.RESCUE,
) -> IncidentView:
    return IncidentView(
        incident_id=incident_id,
        node_id=node_id,
        priority=priority,
        status=status,
        created_tick=created_tick,
        required_unit_type=required_unit_type,
    )


def all_pairs(
    units: tuple[UnitView, ...], incidents: tuple[IncidentView, ...]
) -> frozenset[tuple[str, str]]:
    return frozenset((u.unit_id, i.incident_id) for u in units for i in incidents)


def test_selects_nearest_feasible_unit() -> None:
    context = FakeContext(
        units=(unit("R1", "N1"), unit("R2", "N2")),
        incidents=(incident("I1", "N3", 5),),
        travel_times={("N1", "N3"): 7, ("N2", "N3"): 2},
        allowed_pairs=frozenset({("R1", "I1"), ("R2", "I1")}),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert isinstance(result, Recommendation)
    assert [(a.unitId, a.incidentId, a.estimatedArrivalTicks) for a in result.assignments] == [
        ("R2", "I1", 2)
    ]


def test_higher_priority_incident_gets_the_only_unit() -> None:
    context = FakeContext(
        units=(unit("R1", "N1"),),
        incidents=(incident("LOW", "N2", 2), incident("HIGH", "N3", 5)),
        travel_times={("N1", "N2"): 1, ("N1", "N3"): 6},
        allowed_pairs=frozenset({("R1", "LOW"), ("R1", "HIGH")}),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert [a.incidentId for a in result.assignments] == ["HIGH"]


def test_earlier_creation_tick_breaks_incident_priority_tie() -> None:
    context = FakeContext(
        units=(unit("R1", "N1"),),
        incidents=(incident("I1", "N2", 5, 10), incident("I2", "N3", 5, 2)),
        travel_times={("N1", "N2"): 1, ("N1", "N3"): 4},
        allowed_pairs=frozenset({("R1", "I1"), ("R1", "I2")}),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert result.assignments[0].incidentId == "I2"


def test_incident_id_breaks_tie_if_priority_and_tick_equal() -> None:
    context = FakeContext(
        units=(unit("R1", "N1"),),
        incidents=(incident("I2", "N2", 5, 0), incident("I1", "N3", 5, 0)),
        travel_times={("N1", "N2"): 1, ("N1", "N3"): 8},
        allowed_pairs=frozenset({("R1", "I1"), ("R1", "I2")}),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert result.assignments[0].incidentId == "I1"


def test_unit_id_breaks_equal_travel_time_tie() -> None:
    context = FakeContext(
        units=(unit("R2", "N2"), unit("R1", "N1")),
        incidents=(incident("I1", "N3", 5),),
        travel_times={("N1", "N3"): 4, ("N2", "N3"): 4},
        allowed_pairs=frozenset({("R1", "I1"), ("R2", "I1")}),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert result.assignments[0].unitId == "R1"


def test_shared_feasibility_result_excludes_closer_unit() -> None:
    context = FakeContext(
        units=(unit("R1", "N1"), unit("R2", "N2")),
        incidents=(incident("I1", "N3", 5),),
        travel_times={("N1", "N3"): 1, ("N2", "N3"): 5},
        allowed_pairs=frozenset({("R2", "I1")}),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert result.assignments[0].unitId == "R2"


def test_unreachable_route_is_skipped() -> None:
    context = FakeContext(
        units=(unit("R1", "N1"), unit("R2", "N2")),
        incidents=(incident("I1", "N3", 5),),
        travel_times={("N1", "N3"): None, ("N2", "N3"): 6},
        allowed_pairs=frozenset({("R1", "I1"), ("R2", "I1")}),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert result.assignments[0].unitId == "R2"


def test_same_unit_is_not_assigned_twice() -> None:
    context = FakeContext(
        units=(unit("R1", "N1"),),
        incidents=(incident("I1", "N2", 5), incident("I2", "N3", 3)),
        travel_times={("N1", "N2"): 3, ("N1", "N3"): 2},
        allowed_pairs=frozenset({("R1", "I1"), ("R1", "I2")}),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert len(result.assignments) == 1
    assert result.assignments[0].incidentId == "I1"


def test_no_feasible_assignment_returns_none() -> None:
    context = FakeContext(
        units=(unit("R1", "N1"),),
        incidents=(incident("I1", "N2", 5),),
        travel_times={("N1", "N2"): 2},
        allowed_pairs=frozenset(),
    )
    assert NearestSuitableStrategy().recommend(context) is None


def test_identical_inputs_produce_identical_recommendations() -> None:
    units = (unit("R2", "N2"), unit("R1", "N1"))
    incidents = (incident("I2", "N4", 3), incident("I1", "N3", 5))
    travel_times = {
        ("N1", "N3"): 4,
        ("N2", "N3"): 2,
        ("N1", "N4"): 3,
        ("N2", "N4"): 5,
    }
    allowed = all_pairs(units, incidents)
    first = FakeContext(units, incidents, travel_times, allowed)
    reordered = FakeContext(
        tuple(reversed(units)), tuple(reversed(incidents)), travel_times, allowed
    )

    strategy = NearestSuitableStrategy()
    first_result = strategy.recommend(first)
    second_result = strategy.recommend(reordered)

    assert first_result is not None
    assert second_result is not None
    assert first_result.model_dump() == second_result.model_dump()
    assert first.get_units() == units
    assert first.get_incidents() == incidents
    assert strategy.strategy_id == "nearest_suitable"
    assert strategy.strategy_version == "1.1"
    assert strategy.strategy_config == (
        ("incident_order", "priority_created_tick_id"),
        ("unit_selection", "nearest_available_matching_type"),
    )


@pytest.mark.parametrize("status", [IncidentStatus.RESOLVED, IncidentStatus.FAILED])
def test_finished_incidents_are_skipped(status: IncidentStatus) -> None:
    units = (unit("R1", "N1"),)
    incidents = (incident("DONE", "N2", 5, status=status), incident("I1", "N3", 2))
    context = FakeContext(
        units=units,
        incidents=incidents,
        travel_times={("N1", "N2"): 1, ("N1", "N3"): 4},
        allowed_pairs=all_pairs(units, incidents),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert [a.incidentId for a in result.assignments] == ["I1"]


def test_in_progress_incident_still_gets_the_unit_it_needs() -> None:
    units = (unit("A1", "N1", unit_type=UnitType.AMBULANCE),)
    incidents = (
        incident(
            "I1",
            "N2",
            5,
            status=IncidentStatus.IN_PROGRESS,
            required_unit_type=UnitType.AMBULANCE,
        ),
    )
    context = FakeContext(units, incidents, {("N1", "N2"): 3}, all_pairs(units, incidents))
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert result.assignments[0].unitId == "A1"


def test_incident_that_needs_no_new_unit_is_skipped() -> None:
    units = (unit("R1", "N1"),)
    incidents = (incident("I1", "N2", 5, required_unit_type=None),)
    context = FakeContext(units, incidents, {("N1", "N2"): 1}, all_pairs(units, incidents))
    assert NearestSuitableStrategy().recommend(context) is None


@pytest.mark.parametrize(
    "status",
    [UnitStatus.EN_ROUTE, UnitStatus.ON_SCENE, UnitStatus.TRANSPORTING, UnitStatus.UNAVAILABLE],
)
def test_busy_unit_is_not_reassigned(status: UnitStatus) -> None:
    units = (unit("R1", "N1", status=status), unit("R2", "N2"))
    incidents = (incident("I1", "N3", 5),)
    context = FakeContext(
        units=units,
        incidents=incidents,
        travel_times={("N1", "N3"): 1, ("N2", "N3"): 6},
        allowed_pairs=all_pairs(units, incidents),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert result.assignments[0].unitId == "R2"


def test_unit_type_must_match_what_the_incident_needs() -> None:
    units = (
        unit("A1", "N1", unit_type=UnitType.AMBULANCE),
        unit("F1", "N1", unit_type=UnitType.FIRE),
        unit("R1", "N2", unit_type=UnitType.RESCUE),
    )
    incidents = (incident("I1", "N3", 5, required_unit_type=UnitType.RESCUE),)
    context = FakeContext(
        units=units,
        incidents=incidents,
        travel_times={("N1", "N3"): 1, ("N2", "N3"): 9},
        allowed_pairs=all_pairs(units, incidents),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert result.assignments[0].unitId == "R1"


def test_rescue_and_transport_needs_get_the_matching_unit_types() -> None:
    units = (
        unit("A1", "N1", unit_type=UnitType.AMBULANCE),
        unit("R1", "N1", unit_type=UnitType.RESCUE),
    )
    incidents = (
        incident("TRAPPED", "N2", 5, required_unit_type=UnitType.RESCUE),
        incident(
            "FREED",
            "N3",
            4,
            status=IncidentStatus.IN_PROGRESS,
            required_unit_type=UnitType.AMBULANCE,
        ),
    )
    context = FakeContext(
        units=units,
        incidents=incidents,
        travel_times={("N1", "N2"): 2, ("N1", "N3"): 3},
        allowed_pairs=all_pairs(units, incidents),
    )
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    assert [(a.unitId, a.incidentId) for a in result.assignments] == [
        ("R1", "TRAPPED"),
        ("A1", "FREED"),
    ]


def _one_assignment_context() -> FakeContext:
    units = (unit("R1", "N1"), unit("A1", "N1", unit_type=UnitType.AMBULANCE))
    incidents = (incident("I1", "N2", 5), incident("I2", "N3", 4))
    return FakeContext(
        units=units,
        incidents=incidents,
        travel_times={("N1", "N2"): 2, ("N1", "N3"): 2},
        allowed_pairs=frozenset({("R1", "I1"), ("R1", "I2"), ("A1", "I1")}),
    )


def _recommendation(*pairs: tuple[str, str]) -> Recommendation:
    return Recommendation(
        recommendationId="REC",
        runId="RUN1",
        strategyId="nearest_suitable",
        createdAtTick=3,
        assignments=tuple(
            RecommendedAssignment(unitId=u, incidentId=i, estimatedArrivalTicks=2) for u, i in pairs
        ),
    )


def test_check_recommendation_accepts_the_strategy_output() -> None:
    context = _one_assignment_context()
    result = NearestSuitableStrategy().recommend(context)
    assert result is not None
    check_recommendation(result, context)


@pytest.mark.parametrize(
    ("pairs", "message"),
    [
        ((("R1", "I1"), ("R1", "I2")), "R1 is assigned more than once"),
        ((("A1", "I1"),), "unavailable or the wrong type"),
        ((("R1", "I9"),), "unknown unit or incident"),
    ],
)
def test_check_recommendation_rejects_invalid_output(
    pairs: tuple[tuple[str, str], ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        check_recommendation(_recommendation(*pairs), _one_assignment_context())


def test_check_recommendation_rejects_pair_the_feasibility_check_refuses() -> None:
    context = replace(_one_assignment_context(), allowed_pairs=frozenset())
    with pytest.raises(ValueError, match="rejected by the feasibility check"):
        check_recommendation(_recommendation(("R1", "I1")), context)


# ---------- against the real scenario, road graph and routing ----------


@dataclass(frozen=True)
class ScenarioContext:
    """Builds the strategy's view from a real SimulationState and road graph.

    Stand-in for Dispatch's context: rescue is needed while a victim is trapped,
    transport (ambulance) once they are freed. Feasibility here only checks that
    the unit is available, the type matches and a route exists.
    """

    state: SimulationState
    graph: RoadGraph

    @property
    def run_id(self) -> str:
        return self.state.run_id

    @property
    def tick(self) -> int:
        return self.state.tick

    def get_units(self) -> tuple[UnitView, ...]:
        return tuple(
            UnitView(unit_id=u.id, node_id=u.node_id, status=u.status, unit_type=u.type)
            for u in self.state.units.values()
        )

    def get_incidents(self) -> tuple[IncidentView, ...]:
        views = []
        for inc in self.state.incidents.values():
            victims = [self.state.victims[v] for v in inc.victim_ids]
            needed: UnitType | None = None
            if any(v.status == VictimStatus.TRAPPED for v in victims):
                needed = UnitType.RESCUE
            elif any(v.status == VictimStatus.AWAITING_TRANSPORT for v in victims):
                needed = UnitType.AMBULANCE
            views.append(
                IncidentView(
                    incident_id=inc.incident_id,
                    node_id=inc.node_id,
                    priority=compute_incident_priority(victims, DEFAULT_RULES),
                    status=derive_incident_status(victims, has_active_assignment=False),
                    created_tick=inc.created_tick,
                    required_unit_type=needed,
                )
            )
        return tuple(views)

    def get_travel_ticks(self, start_node_id: str, end_node_id: str) -> int | None:
        matrix = travel_ticks_matrix(
            self.graph,
            self.state.edge_states,
            [start_node_id],
            [end_node_id],
            self.state.scenario.tickDurationSeconds,
        )
        return matrix[(start_node_id, end_node_id)]

    def is_assignment_feasible(self, unit_id: str, incident_id: str) -> bool:
        unit_state = self.state.units[unit_id]
        view = next(i for i in self.get_incidents() if i.incident_id == incident_id)
        return (
            unit_state.status == UnitStatus.AVAILABLE
            and unit_state.type == view.required_unit_type
            and self.get_travel_ticks(unit_state.node_id, view.node_id) is not None
        )


def _scenario_context() -> ScenarioContext:
    scenario, map_def = load_scenario_with_map(
        ROOT / "scenarios" / "earthquake_small.json",
        ROOT / "scenarios" / "maps",
    )
    state = initialize_state("run-1", scenario, map_def)
    return ScenarioContext(state=state, graph=RoadGraph.from_map(map_def))


def test_real_scenario_sends_the_rescue_unit_to_the_most_urgent_incident() -> None:
    context = _scenario_context()

    result = NearestSuitableStrategy().recommend(context)

    # Every victim starts trapped, so only the one rescue unit can be sent, and
    # it goes to the priority-5 incident. Ambulances and the fire unit stay put.
    assert result is not None
    assert [(a.unitId, a.incidentId) for a in result.assignments] == [("unit-004", "inc-001")]
    expected_ticks = context.get_travel_ticks("n2", "n4")
    assert result.assignments[0].estimatedArrivalTicks == expected_ticks
    check_recommendation(result, context)
    assert NearestSuitableStrategy().recommend(_scenario_context()) == result
