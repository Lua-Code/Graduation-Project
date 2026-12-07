from dataclasses import FrozenInstanceError

import pytest

from drsim.ai.strategies.base import (
    DispatchStrategy,
    IncidentView,
    StrategyContext,
    UnitView,
    VictimView,
)
from drsim.shared.enums import IncidentStatus, UnitStatus, UnitType
from drsim.shared.schemas import Recommendation, RecommendedAssignment, Scalar


class FakeContext:
    def __init__(self, feasible: bool = True) -> None:
        self.feasible = feasible
        self._units = (
            UnitView(
                unit_id="R1",
                node_id="N1",
                status=UnitStatus.AVAILABLE,
                unit_type=UnitType.RESCUE,
            ),
        )
        self._incidents = (
            IncidentView(
                incident_id="I1",
                node_id="N2",
                priority=5,
                status=IncidentStatus.OPEN,
                created_tick=0,
                required_unit_type=UnitType.RESCUE,
            ),
        )

    @property
    def run_id(self) -> str:
        return "RUN1"

    @property
    def tick(self) -> int:
        return 3

    def get_units(self) -> tuple[UnitView, ...]:
        return self._units

    def get_incidents(self) -> tuple[IncidentView, ...]:
        return self._incidents

    def get_victims(self) -> tuple[VictimView, ...]:
        return ()

    def get_travel_ticks(self, start_node_id: str, end_node_id: str) -> int | None:
        if (start_node_id, end_node_id) == ("N1", "N2"):
            return 4
        return None

    def is_assignment_feasible(self, unit_id: str, incident_id: str) -> bool:
        return self.feasible and (unit_id, incident_id) == ("R1", "I1")


class FakeStrategy:
    @property
    def strategy_id(self) -> str:
        return "test_strategy"

    @property
    def strategy_version(self) -> str:
        return "1.0"

    @property
    def strategy_config(self) -> tuple[tuple[str, Scalar], ...]:
        return (("test_mode", True),)

    def recommend(self, context: StrategyContext) -> Recommendation | None:
        unit = context.get_units()[0]
        incident = context.get_incidents()[0]

        if not context.is_assignment_feasible(unit.unit_id, incident.incident_id):
            return None

        travel_ticks = context.get_travel_ticks(unit.node_id, incident.node_id)
        if travel_ticks is None:
            return None

        return Recommendation(
            recommendationId="REC1",
            runId=context.run_id,
            strategyId=self.strategy_id,
            createdAtTick=context.tick,
            assignments=(
                RecommendedAssignment(
                    unitId=unit.unit_id,
                    incidentId=incident.incident_id,
                    estimatedArrivalTicks=travel_ticks,
                ),
            ),
            rationale="Test-only recommendation",
        )


def test_strategy_uses_the_shared_interface_and_returns_recommendation() -> None:
    strategy: DispatchStrategy = FakeStrategy()
    context: StrategyContext = FakeContext()

    result = strategy.recommend(context)

    assert isinstance(result, Recommendation)
    assert result.runId == "RUN1"
    assert result.strategyId == "test_strategy"
    assert result.createdAtTick == 3
    assert result.assignments[0].unitId == "R1"
    assert result.assignments[0].estimatedArrivalTicks == 4


def test_strategy_metadata_is_identifiable() -> None:
    strategy: DispatchStrategy = FakeStrategy()

    assert strategy.strategy_id == "test_strategy"
    assert strategy.strategy_version == "1.0"
    assert strategy.strategy_config == (("test_mode", True),)


def test_read_only_views_and_strategy_do_not_change_inputs() -> None:
    context = FakeContext()
    before_units = context.get_units()
    before_incidents = context.get_incidents()

    result = FakeStrategy().recommend(context)

    assert result is not None
    assert context.get_units() == before_units
    assert context.get_incidents() == before_incidents

    field_name = "status"

    with pytest.raises(FrozenInstanceError):
        setattr(before_units[0], field_name, UnitStatus.UNAVAILABLE)


def test_no_feasible_assignment_returns_none() -> None:
    assert FakeStrategy().recommend(FakeContext(feasible=False)) is None
