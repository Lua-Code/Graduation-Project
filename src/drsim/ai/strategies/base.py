from dataclasses import dataclass
from typing import Protocol

from drsim.shared.enums import IncidentStatus, UnitStatus, UnitType, VictimHealth, VictimStatus
from drsim.shared.schemas import Recommendation, Scalar


@dataclass(frozen=True)
class UnitView:
    unit_id: str
    node_id: str
    status: UnitStatus
    unit_type: UnitType


@dataclass(frozen=True)
class IncidentView:
    incident_id: str
    node_id: str
    priority: int
    status: IncidentStatus
    created_tick: int
    required_unit_type: UnitType | None


@dataclass(frozen=True)
class VictimView:
    """Read-only, current-tick facts about one victim.

    Mirrors the public VictimSummary in the snapshot. Severity and future
    health are not included on purpose: strategies only see what an operator
    could see right now.
    """

    victim_id: str
    incident_id: str
    status: VictimStatus
    health_state: VictimHealth
    health: float  # 0-100, illustrative simulator value


class StrategyContext(Protocol):
    @property
    def run_id(self) -> str:
        """Return the current simulation run ID."""
        ...

    @property
    def tick(self) -> int:
        """Return the current simulation tick."""
        ...

    def get_units(self) -> tuple[UnitView, ...]:
        """Return read-only information about all units."""
        ...

    def get_incidents(self) -> tuple[IncidentView, ...]:
        """Return read-only information about all incidents."""
        ...

    def get_victims(self) -> tuple[VictimView, ...]:
        """Return read-only, current-tick information about all victims."""
        ...

    def get_travel_ticks(
        self,
        start_node_id: str,
        end_node_id: str,
    ) -> int | None:
        """Return travel time in ticks, or None if unreachable."""
        ...

    def is_assignment_feasible(
        self,
        unit_id: str,
        incident_id: str,
    ) -> bool:
        """Return True if assigning the unit to the incident is feasible."""
        ...


class DispatchStrategy(Protocol):
    """Common interface for heuristic and optimization strategies."""

    @property
    def strategy_id(self) -> str:
        """Return the unique name of the strategy."""
        ...

    @property
    def strategy_version(self) -> str:
        """Return the version of the strategy implementation."""
        ...

    @property
    def strategy_config(self) -> tuple[tuple[str, Scalar], ...]:
        """Return configuration entries in a stable, sorted order."""
        ...

    def recommend(
        self,
        context: StrategyContext,
    ) -> Recommendation | None:
        """Generate recommendations without modifying simulation state.

        Return None when no feasible assignment is found.
        """
        ...
