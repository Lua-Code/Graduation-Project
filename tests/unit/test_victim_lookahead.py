import ast
import inspect
import random
from dataclasses import FrozenInstanceError

import pytest

import drsim.ai.forecasting.victim_lookahead as lookahead_module
from drsim.ai.forecasting.victim_lookahead import (
    DEFAULT_ASSUMPTIONS,
    LookaheadAssumptions,
    VictimLookahead,
    lookahead_victim,
    lookahead_victims,
    loss_range,
    ticks_until_below,
    ticks_until_zero,
)
from drsim.ai.strategies.base import IncidentView, UnitView, VictimView
from drsim.shared.enums import VictimHealth, VictimStatus
from drsim.simulation.entities.incident_models import DEFAULT_RULES, Severity, Victim
from drsim.simulation.entities.incident_workflow import update_health


class FakeContext:
    """Read-only test context. Note it has no scenario, severity or road data."""

    def __init__(self, victims: tuple[VictimView, ...], tick: int = 20) -> None:
        self._victims = victims
        self._tick = tick

    @property
    def run_id(self) -> str:
        return "RUN1"

    @property
    def tick(self) -> int:
        return self._tick

    def get_units(self) -> tuple[UnitView, ...]:
        return ()

    def get_incidents(self) -> tuple[IncidentView, ...]:
        return ()

    def get_victims(self) -> tuple[VictimView, ...]:
        return self._victims

    def get_travel_ticks(self, start_node_id: str, end_node_id: str) -> int | None:
        return None

    def is_assignment_feasible(self, unit_id: str, incident_id: str) -> bool:
        return False


def victim(
    victim_id: str,
    health: float,
    status: VictimStatus = VictimStatus.TRAPPED,
    incident_id: str = "INC1",
) -> VictimView:
    # health_state is not used by the lookahead, so a fixed value is fine here.
    return VictimView(
        victim_id=victim_id,
        incident_id=incident_id,
        status=status,
        health_state=VictimHealth.INJURED,
        health=health,
    )


# ---------- small helpers ----------


def test_ticks_until_below_counts_updates_until_strictly_below() -> None:
    # 42 -> 30 takes 24 updates at 0.5, and one more to go below 30.
    assert ticks_until_below(42.0, 30.0, 0.5) == 25
    assert ticks_until_below(30.0, 30.0, 0.5) == 1  # exactly 30 is still INJURED
    assert ticks_until_below(29.9, 30.0, 0.5) == 0


def test_ticks_until_zero() -> None:
    assert ticks_until_zero(42.0, 0.5) == 84
    assert ticks_until_zero(0.3, 0.5) == 1
    assert ticks_until_zero(0.0, 0.5) == 0


def test_float_noise_does_not_shift_a_tick() -> None:
    # 70 / 0.2 is 349.99999999999994 in floating point, but the answer is 350.
    assert ticks_until_zero(70.0, 0.2) == 350
    assert ticks_until_below(70.0, 30.0, 0.2) == 201


def test_transit_halves_the_loss() -> None:
    assert loss_range(VictimStatus.TRAPPED, DEFAULT_ASSUMPTIONS) == (0.5, 0.05)
    assert loss_range(VictimStatus.IN_TRANSIT, DEFAULT_ASSUMPTIONS) == (0.25, 0.025)


# ---------- one victim ----------


def test_worked_example_trapped_victim() -> None:
    result = lookahead_victim(victim("V1", 42.0), horizon_ticks=60)

    assert result.ticks_to_critical_earliest == 25
    assert result.ticks_to_critical_latest == 241
    assert result.ticks_to_death_earliest == 84
    assert result.ticks_to_death_latest == 840
    assert result.at_risk_within_horizon is False
    assert "critical in 25-241 ticks" in result.reason
    assert "death in 84-840 ticks" in result.reason


def test_in_transit_victim_takes_twice_as_long() -> None:
    result = lookahead_victim(victim("V1", 42.0, VictimStatus.IN_TRANSIT))
    assert result.ticks_to_death_earliest == 168
    assert result.ticks_to_death_latest == 1680


def test_already_critical_victim() -> None:
    result = lookahead_victim(victim("V1", 10.0))
    assert result.ticks_to_critical_earliest == 0
    assert result.ticks_to_critical_latest == 0
    assert "already critical" in result.reason


def test_at_risk_flag_uses_the_fastest_rate_and_includes_the_horizon() -> None:
    # 30 health at 0.5 per tick: earliest death in exactly 60 ticks.
    assert lookahead_victim(victim("V1", 30.0), horizon_ticks=60).at_risk_within_horizon
    assert not lookahead_victim(victim("V1", 30.0), horizon_ticks=59).at_risk_within_horizon
    assert "AT RISK" in lookahead_victim(victim("V1", 30.0), horizon_ticks=60).reason


def test_non_deteriorating_victim_is_rejected() -> None:
    with pytest.raises(ValueError, match="no longer loses health"):
        lookahead_victim(victim("V1", 80.0, VictimStatus.AT_HOSPITAL))


def test_result_is_frozen() -> None:
    result = lookahead_victim(victim("V1", 42.0))
    with pytest.raises(FrozenInstanceError):
        result.health = 1.0  # type: ignore[misc]


# ---------- whole context ----------


def test_only_deteriorating_victims_are_included() -> None:
    victims = (
        victim("V1", 50.0, VictimStatus.TRAPPED),
        victim("V2", 50.0, VictimStatus.AWAITING_TRANSPORT),
        victim("V3", 50.0, VictimStatus.IN_TRANSIT),
        victim("V4", 80.0, VictimStatus.AT_HOSPITAL),
        victim("V5", 0.0, VictimStatus.DEAD),
    )
    ids = {e.victim_id for e in lookahead_victims(FakeContext(victims))}
    assert ids == {"V1", "V2", "V3"}


def test_sorted_by_earliest_death_then_health_then_id() -> None:
    victims = (
        victim("V3", 50.0),
        victim("V1", 20.0, VictimStatus.IN_TRANSIT),  # 20 / 0.25 = 80 ticks
        victim("V2", 40.0),  # 40 / 0.5 = 80 ticks, but higher health
        victim("V0", 50.0),
    )
    result = lookahead_victims(FakeContext(victims))
    assert [e.victim_id for e in result] == ["V1", "V2", "V0", "V3"]


def test_order_of_input_does_not_matter_and_runs_repeat() -> None:
    victims = [victim(f"V{i}", float(h)) for i, h in enumerate((5, 50, 30, 30, 90, 1))]
    expected = lookahead_victims(FakeContext(tuple(victims)))

    rng = random.Random(7)
    for _ in range(5):
        rng.shuffle(victims)
        assert lookahead_victims(FakeContext(tuple(victims))) == expected


def test_empty_context_gives_empty_result() -> None:
    assert lookahead_victims(FakeContext(())) == ()


def test_negative_horizon_is_rejected() -> None:
    with pytest.raises(ValueError):
        lookahead_victims(FakeContext(()), horizon_ticks=-1)


def test_bad_assumptions_are_rejected() -> None:
    with pytest.raises(ValueError):
        LookaheadAssumptions(fastest_loss_per_tick=0.01, slowest_loss_per_tick=0.05)
    with pytest.raises(ValueError):
        LookaheadAssumptions(transit_factor=0.0)


def test_returns_victim_lookahead_entries() -> None:
    result = lookahead_victims(FakeContext((victim("V1", 42.0),)))
    assert isinstance(result[0], VictimLookahead)


# ---------- information boundary ----------


def test_module_does_not_import_the_simulation() -> None:
    tree = ast.parse(inspect.getsource(lookahead_module))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    assert not [name for name in imported if name.startswith("drsim.simulation")]


# ---------- sync with the real simulation rule ----------


def test_assumptions_match_simulation_rules() -> None:
    rates = DEFAULT_RULES.deterioration_per_tick.values()
    assert DEFAULT_ASSUMPTIONS.incident_rule_version == DEFAULT_RULES.rule_version
    assert DEFAULT_ASSUMPTIONS.fastest_loss_per_tick == max(rates)
    assert DEFAULT_ASSUMPTIONS.slowest_loss_per_tick == min(rates)
    assert DEFAULT_ASSUMPTIONS.transit_factor == DEFAULT_RULES.transit_deterioration_factor
    assert DEFAULT_ASSUMPTIONS.critical_below == DEFAULT_RULES.injured_from


def _simulate(severity: Severity, health: float, status: VictimStatus) -> tuple[int, int]:
    """Run the real health rule until death. Return (ticks to critical, ticks to death)."""
    sim_victim = Victim("V1", "INC1", severity, health, status)
    ticks = 0
    to_critical = 0 if health < DEFAULT_RULES.injured_from else None
    while sim_victim.status != VictimStatus.DEAD:
        sim_victim = update_health(sim_victim, DEFAULT_RULES).victim
        ticks += 1
        if to_critical is None and sim_victim.health < DEFAULT_RULES.injured_from:
            to_critical = ticks
    assert to_critical is not None
    return to_critical, ticks


@pytest.mark.parametrize("severity", list(Severity))
@pytest.mark.parametrize("status", [VictimStatus.TRAPPED, VictimStatus.IN_TRANSIT])
@pytest.mark.parametrize("health", [90.0, 70.0, 50.0, 42.3, 30.0, 12.0])
def test_real_outcome_falls_inside_the_range(
    severity: Severity, status: VictimStatus, health: float
) -> None:
    actual_critical, actual_death = _simulate(severity, health, status)
    result = lookahead_victim(victim("V1", health, status))

    assert result.ticks_to_critical_earliest <= actual_critical <= result.ticks_to_critical_latest
    assert result.ticks_to_death_earliest <= actual_death <= result.ticks_to_death_latest
    if severity == Severity.CRITICAL:
        assert actual_death == result.ticks_to_death_earliest
        assert actual_critical == result.ticks_to_critical_earliest
    if severity == Severity.MINOR:
        assert actual_death == result.ticks_to_death_latest
        assert actual_critical == result.ticks_to_critical_latest
