import random
from dataclasses import FrozenInstanceError

import pytest

from drsim.ai.strategies.base import IncidentView, StrategyContext, UnitView, VictimView
from drsim.ai.triage.victim_triage import (
    TriageEntry,
    is_actionable_victim,
    triage_sort_key,
    triage_victims,
    wait_ticks,
)
from drsim.shared.enums import IncidentStatus, UnitType, VictimHealth, VictimStatus


class FakeContext:
    """Read-only test context: only what triage needs."""

    def __init__(
        self,
        incidents: tuple[IncidentView, ...],
        victims: tuple[VictimView, ...],
        tick: int = 20,
    ) -> None:
        self._incidents = incidents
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
        return self._incidents

    def get_victims(self) -> tuple[VictimView, ...]:
        return self._victims

    def get_travel_ticks(self, start_node_id: str, end_node_id: str) -> int | None:
        return None

    def is_assignment_feasible(self, unit_id: str, incident_id: str) -> bool:
        return False


def incident(incident_id: str, priority: int, created_tick: int = 0) -> IncidentView:
    return IncidentView(
        incident_id=incident_id,
        node_id="N1",
        priority=priority,
        status=IncidentStatus.OPEN,
        created_tick=created_tick,
        required_unit_type=UnitType.RESCUE,
    )


def victim(
    victim_id: str,
    incident_id: str,
    health: float = 50.0,
    status: VictimStatus = VictimStatus.TRAPPED,
    health_state: VictimHealth = VictimHealth.INJURED,
) -> VictimView:
    return VictimView(
        victim_id=victim_id,
        incident_id=incident_id,
        status=status,
        health_state=health_state,
        health=health,
    )


def ranked_ids(context: StrategyContext) -> list[str]:
    return [entry.victim_id for entry in triage_victims(context)]


# ---------- the rules, one at a time ----------


def test_higher_priority_goes_first() -> None:
    context = FakeContext(
        incidents=(incident("I1", 2), incident("I2", 5)),
        victims=(victim("V1", "I1", health=10.0), victim("V2", "I2", health=90.0)),
    )

    # V1 is in worse health, but priority is the first rule.
    assert ranked_ids(context) == ["V2", "V1"]


def test_same_priority_lower_health_goes_first() -> None:
    context = FakeContext(
        incidents=(incident("I1", 4, created_tick=0), incident("I2", 4, created_tick=15)),
        victims=(victim("V1", "I1", health=60.0), victim("V2", "I2", health=25.0)),
    )

    # V1 has waited longer, but health comes before waiting time.
    assert ranked_ids(context) == ["V2", "V1"]


def test_same_priority_and_health_longer_wait_goes_first() -> None:
    context = FakeContext(
        incidents=(incident("I1", 3, created_tick=12), incident("I2", 3, created_tick=2)),
        victims=(victim("V1", "I1"), victim("V2", "I2")),
        tick=20,
    )

    assert ranked_ids(context) == ["V2", "V1"]


def test_full_tie_goes_to_smaller_victim_id() -> None:
    context = FakeContext(
        incidents=(incident("I1", 3),),
        victims=(victim("V9", "I1"), victim("V10", "I1"), victim("V2", "I1")),
    )

    # Plain string order, so "V10" < "V2" < "V9".
    assert ranked_ids(context) == ["V10", "V2", "V9"]


# ---------- who is ranked ----------


@pytest.mark.parametrize(
    "status", [VictimStatus.IN_TRANSIT, VictimStatus.AT_HOSPITAL, VictimStatus.DEAD]
)
def test_victims_who_no_longer_need_help_are_left_out(status: VictimStatus) -> None:
    context = FakeContext(
        incidents=(incident("I1", 5),),
        victims=(victim("V1", "I1", status=status), victim("V2", "I1")),
    )

    assert ranked_ids(context) == ["V2"]


def test_awaiting_transport_is_still_ranked() -> None:
    awaiting = victim("V1", "I1", status=VictimStatus.AWAITING_TRANSPORT)

    assert is_actionable_victim(awaiting)
    assert ranked_ids(FakeContext((incident("I1", 3),), (awaiting,))) == ["V1"]


def test_nobody_to_triage_returns_empty() -> None:
    assert triage_victims(FakeContext((), ())) == ()

    only_done = FakeContext(
        (incident("I1", 3),), (victim("V1", "I1", status=VictimStatus.AT_HOSPITAL),)
    )
    assert triage_victims(only_done) == ()


def test_unknown_incident_raises() -> None:
    context = FakeContext(incidents=(), victims=(victim("V1", "MISSING"),))

    with pytest.raises(ValueError, match="unknown incident MISSING"):
        triage_victims(context)


# ---------- determinism ----------


def test_input_order_does_not_change_the_result() -> None:
    incidents = (incident("I1", 5, 0), incident("I2", 3, 4), incident("I3", 3, 9))
    victims = (
        victim("V1", "I1", health=40.0),
        victim("V2", "I2", health=40.0),
        victim("V3", "I3", health=40.0),
        victim("V4", "I2", health=20.0),
        victim("V5", "I3", health=20.0),
        victim("V6", "I1", status=VictimStatus.DEAD),
    )
    expected = triage_victims(FakeContext(incidents, victims))

    rng = random.Random(7)
    for _ in range(20):
        shuffled_victims = list(victims)
        shuffled_incidents = list(incidents)
        rng.shuffle(shuffled_victims)
        rng.shuffle(shuffled_incidents)
        context = FakeContext(tuple(shuffled_incidents), tuple(shuffled_victims))
        assert triage_victims(context) == expected

    assert [entry.victim_id for entry in expected] == ["V1", "V4", "V5", "V2", "V3"]


def test_triage_does_not_change_the_context() -> None:
    incidents = (incident("I1", 3),)
    victims = (victim("V1", "I1"),)
    context = FakeContext(incidents, victims)

    entries = triage_victims(context)

    assert context.get_incidents() == incidents
    assert context.get_victims() == victims
    field_name = "rank"
    with pytest.raises(FrozenInstanceError):
        setattr(entries[0], field_name, 99)


# ---------- explanation ----------


def test_entry_holds_the_facts_and_a_readable_reason() -> None:
    context = FakeContext(
        incidents=(incident("I1", 5, created_tick=6),),
        victims=(victim("V3", "I1", health=22.0, health_state=VictimHealth.CRITICAL),),
        tick=20,
    )

    (entry,) = triage_victims(context)

    assert entry == TriageEntry(
        rank=1,
        victim_id="V3",
        incident_id="I1",
        priority=5,
        health=22.0,
        health_state=VictimHealth.CRITICAL,
        wait_ticks=14,
        reason="V3 (I1): priority 5, health 22 (critical), waiting 14 ticks, trapped",
    )


def test_ranks_count_up_from_one() -> None:
    context = FakeContext(
        incidents=(incident("I1", 5), incident("I2", 1)),
        victims=(victim("V1", "I2"), victim("V2", "I1")),
    )

    assert [(e.rank, e.victim_id) for e in triage_victims(context)] == [(1, "V2"), (2, "V1")]


# ---------- small helpers ----------


def test_wait_ticks_is_never_negative() -> None:
    assert wait_ticks(incident("I1", 3, created_tick=5), current_tick=12) == 7
    assert wait_ticks(incident("I1", 3, created_tick=30), current_tick=12) == 0


def test_sort_key_orders_by_the_documented_rules() -> None:
    keys = [
        triage_sort_key(3, 50.0, 4, "V1"),
        triage_sort_key(5, 90.0, 0, "V2"),
        triage_sort_key(3, 20.0, 0, "V3"),
        triage_sort_key(3, 50.0, 9, "V4"),
    ]

    assert sorted(keys) == [keys[1], keys[2], keys[3], keys[0]]
