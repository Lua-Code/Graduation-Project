from dataclasses import replace

import pytest

from drsim.shared.enums import EventType, VictimStatus
from drsim.simulation.engine import tick
from drsim.simulation.entities.incident_models import DEFAULT_RULES, FASTER_RULES, IncidentRules
from drsim.simulation.snapshot import build_snapshot
from drsim.simulation.state import initialize_state
from drsim.simulation.world.loader import load_scenario_with_map
from tests.unit.test_state_init import ROOT, _state


def _state_with(rules: IncidentRules):
    scenario, map_def = load_scenario_with_map(
        ROOT / "scenarios" / "earthquake_small.json", ROOT / "scenarios" / "maps"
    )
    return initialize_state("run-1", scenario, map_def, rules)


def test_step_lowers_every_victims_health_by_its_severity_rate():
    s = _state()
    before = dict(s.victims)
    tick.step(s)
    for vid, v in s.victims.items():
        rate = DEFAULT_RULES.deterioration_per_tick[v.severity]
        assert v.health == pytest.approx(before[vid].health - rate)


def test_engine_uses_the_rules_stored_in_state():
    nominal, faster = _state(), _state_with(FASTER_RULES)
    for _ in range(10):
        tick.step(nominal)
        tick.step(faster)
    for vid in nominal.victims:
        assert faster.victims[vid].health < nominal.victims[vid].health


def test_death_event_is_recorded_with_the_tick():
    s = _state()
    vid = sorted(s.victims)[0]
    s.victims[vid] = replace(s.victims[vid], health=0.1)
    tick.step(s)
    assert s.victims[vid].status == VictimStatus.DEAD
    deaths = [(t, e.entity_id) for t, e in s.events if e.type == EventType.VICTIM_DIED]
    assert deaths == [(0, vid)]


def test_dead_victim_does_not_produce_a_second_event():
    s = _state()
    vid = sorted(s.victims)[0]
    s.victims[vid] = replace(s.victims[vid], health=0.1)
    for _ in range(5):
        tick.step(s)
    assert [e.type for _, e in s.events].count(EventType.VICTIM_DIED) == 1


def test_only_the_health_phase_changes_health():
    s = _state()
    before = {k: v.health for k, v in s.victims.items()}
    for phase in tick.PHASES:
        if phase is not tick.update_victim_health:
            phase(s)
    assert {k: v.health for k, v in s.victims.items()} == before


def test_snapshot_uses_the_state_rules():
    s = _state_with(replace(DEFAULT_RULES, stable_from=200.0))
    health_states = {v.healthState for v in build_snapshot(s).victims}
    assert "stable" not in {h.value for h in health_states}


def test_same_seed_same_health_and_event_trace():
    a, b = _state(), _state()
    for _ in range(40):
        tick.step(a)
        tick.step(b)
        assert a.victims == b.victims
        assert a.events == b.events
