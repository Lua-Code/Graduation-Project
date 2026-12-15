from dataclasses import replace

import pytest

from drsim.shared.enums import EventType, VictimHealth, VictimStatus
from drsim.simulation.entities.incident_models import (
    DEFAULT_RULES,
    FASTER_RULES,
    NOMINAL_RULES,
    RULE_PRESETS,
    SLOWER_RULES,
    Severity,
    Victim,
    rules_for_preset,
)
from drsim.simulation.entities.incident_rules import health_state
from drsim.simulation.entities.incident_workflow import apply_health_phase, update_health


def make_victim(victim_id="v1", severity=Severity.CRITICAL, health=50.0, **kw) -> Victim:
    return Victim(victim_id, "i1", severity, health, **kw)


def health_after(rules, ticks, **kw) -> float:
    victim = make_victim(**kw)
    for _ in range(ticks):
        victim = update_health(victim, rules).victim
    return victim.health


# ---------- presets ----------


def test_presets_order_slower_nominal_faster():
    slower = health_after(SLOWER_RULES, 20)
    nominal = health_after(NOMINAL_RULES, 20)
    faster = health_after(FASTER_RULES, 20)
    assert faster < nominal < slower < 50.0


def test_preset_rates_are_scaled_copies_of_nominal():
    for severity in Severity:
        base = NOMINAL_RULES.deterioration_per_tick[severity]
        assert SLOWER_RULES.deterioration_per_tick[severity] == pytest.approx(base * 0.5)
        assert FASTER_RULES.deterioration_per_tick[severity] == pytest.approx(base * 2.0)


def test_preset_versions_are_distinct_and_nominal_is_default():
    versions = {r.rule_version for r in RULE_PRESETS.values()}
    assert len(versions) == 3
    assert NOMINAL_RULES == DEFAULT_RULES


def test_presets_only_change_deterioration():
    for rules in (SLOWER_RULES, FASTER_RULES):
        assert rules.initial_health_by_severity == DEFAULT_RULES.initial_health_by_severity
        assert rules.stable_from == DEFAULT_RULES.stable_from
        assert rules.death_threshold == DEFAULT_RULES.death_threshold
        assert rules.rescue_duration_ticks == DEFAULT_RULES.rescue_duration_ticks


def test_rules_for_preset_lookup_and_unknown_name():
    assert rules_for_preset("faster") is FASTER_RULES
    with pytest.raises(ValueError, match="Unknown rules preset 'turbo'"):
        rules_for_preset("turbo")


# ---------- configurable death threshold ----------


def test_default_death_threshold_is_zero():
    assert DEFAULT_RULES.death_threshold == 0.0


def test_custom_death_threshold_kills_earlier():
    rules = replace(DEFAULT_RULES, death_threshold=10.0)
    t = update_health(make_victim(health=10.2), rules)  # 10.2 - 0.5 = 9.7 <= 10
    assert t.victim.status == VictimStatus.DEAD
    assert [e.type for e in t.events] == [EventType.VICTIM_DIED]
    assert health_state(9.7, rules) == VictimHealth.DEAD
    assert health_state(10.5, rules) == VictimHealth.CRITICAL


# ---------- deterioration while waiting ----------


def test_health_drops_at_full_rate_while_awaiting_rescue():
    v = make_victim(status=VictimStatus.TRAPPED, rescue_progress_ticks=0)
    after = update_health(v, DEFAULT_RULES).victim
    assert after.health == pytest.approx(50.0 - 0.5)


def test_health_drops_at_full_rate_while_awaiting_transport():
    v = make_victim(status=VictimStatus.AWAITING_TRANSPORT)
    after = update_health(v, DEFAULT_RULES).victim
    assert after.health == pytest.approx(50.0 - 0.5)
    assert after.status == VictimStatus.AWAITING_TRANSPORT


# ---------- health phase ----------


def test_health_phase_updates_all_victims_in_sorted_id_order():
    victims = {
        "b": make_victim("b", Severity.CRITICAL, 0.2),
        "a": make_victim("a", Severity.CRITICAL, 0.2),
        "c": make_victim("c", Severity.MINOR, 90.0),
    }
    result = apply_health_phase(victims, DEFAULT_RULES)
    assert list(result.victims) == ["a", "b", "c"]
    assert [e.entity_id for e in result.events] == ["a", "b"]  # both died, sorted by ID
    assert result.victims["c"].health == pytest.approx(89.95)


def test_health_phase_leaves_terminal_victims_alone():
    dead = make_victim("d", status=VictimStatus.DEAD, health=0.0)
    done = make_victim("h", status=VictimStatus.AT_HOSPITAL, health=33.0)
    result = apply_health_phase({"d": dead, "h": done}, DEFAULT_RULES)
    assert result.victims == {"d": dead, "h": done}
    assert result.events == ()


def test_health_phase_does_not_mutate_its_input():
    victims = {"a": make_victim("a")}
    snapshot = dict(victims)
    apply_health_phase(victims, DEFAULT_RULES)
    assert victims == snapshot


def test_health_phase_is_deterministic():
    victims = {
        "a": make_victim("a", Severity.SERIOUS, 70.0),
        "b": make_victim("b", Severity.CRITICAL, 50.0),
    }

    def run():
        current = victims
        trace = []
        for _ in range(30):
            result = apply_health_phase(current, FASTER_RULES)
            current = result.victims
            trace.append((dict(current), result.events))
        return trace

    assert run() == run()
