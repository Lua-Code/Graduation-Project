# ADR-0004: Scenario loading: validation and the road-damage schedule

- Status: Proposed
- Card: KAN-86
- Date: 2026-12-05
- Deciders: Kevin
- Relates to: KAN-15, integration guide §6, ScenarioConfig `scheduledEvents`

## Context
The loader checks the map ID, the epicentre and node references. `validate_map` and
`validate_scenario` (`world/validation.py`) add semantic checks but run only in tests, so
a hand-made scenario could run with a disconnected map or an unreachable incident. The
loader also does not yet generate the road-damage schedule, so `scheduledEvents` is empty
at run time and `load_scheduled_events` is a placeholder.

## Decision
1. `load_scenario_with_map` calls `validate_map` and `validate_scenario` and raises
   `ScenarioLoadError` listing every problem. There is no warning mode and no opt-out flag.
2. Duplicate unit and incident IDs are enforced in `ScenarioConfig` (separate card).
3. The loader calls `generate_road_damage_schedule` once and writes `scheduledEvents`,
   sorted, and records the generator's version (`road-damage-1.0`) in `damageRuleVersion`.
   `ruleVersion` is not changed.
4. `scheduledEvents` written by hand in a scenario file are rejected with
   `ScenarioLoadError`, so the schedule has one source.
5. `load_scheduled_events` applies the events due at `state.tick`, per ADR-0003.

## Consequences
- An invalid scenario never runs. Every committed scenario must pass, and the catalog
  test keeps checking that.
- A check that proves too strict is relaxed, not downgraded to a warning.
- `ruleVersion` keeps naming the whole rule set (earthquake, triage, health; contract §5.2).
  `damageRuleVersion` names only the damage rule. A later rule set that needs its own
  version gets its own field.
- Item 2 is a contract change and needs a note to Gamal.