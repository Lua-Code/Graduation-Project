# ADR-0004: Scenario loading: validation and the road-damage schedule

- Status: Proposed
- Card: KAN-86
- Date: 2026-12-05
- Deciders: Kevin
- Relates to: KAN-15, integration guide §6, ScenarioConfig `scheduledEvents`

## Context
The loader checks the map ID, the epicentre and node references. `validate_map` and
`validate_scenario` (world/validation.py) add semantic checks but run only in tests, so a
hand-made scenario could run with a disconnected map or an unreachable incident. The
loader also does not yet generate the road-damage schedule (B2).

## Decision
1. `load_scenario_with_map` calls `validate_map` and `validate_scenario` and raises
   `ScenarioLoadError` listing every problem. There is no warning mode and no opt-out flag.
2. Duplicate unit and incident IDs are enforced in `ScenarioConfig` (separate card).
3. The loader calls `generate_road_damage_schedule` once and writes `scheduledEvents`,
   sorted, with `ruleVersion` set to [decide: the rule's version / mapped to the contract value].
4. `scheduledEvents` written by hand in a scenario file are [decide: rejected / ignored],
   so the schedule has one source.

## Consequences
- An invalid scenario never runs; every committed scenario must pass, and the catalog
  test keeps checking that.
- A check that proves too strict is relaxed, not downgraded to a warning.
- Changing the contract needs a note to Gamal.