# ADR-0003: Tick phase order and tick-0 semantics

- Status: Proposed
- Date: 2026-11-28
- Deciders: Kevin, Sayed
- Relates to: KAN-15, KAN-86, integration guide §6, ScenarioConfig `scheduledEvents`,
  ADR-0002, ADR-0004

## Context
The integration guide §6 defines a 10-step tick. The engine needs one fixed,
deterministic order, and a rule for which tick the first step processes.
Road damage is generated once at scenario load and stored as scheduled events.

## Decision
1. Simulated time = `tick * tickDurationSeconds` (`ScenarioConfig`). No other
   tick length is assumed anywhere in the engine.
2. `step(state)` runs the phases below against `state.tick`, then increments
   `state.tick`. The first call processes tick 0, so a snapshot taken before
   the first step shows the intact map.
3. Phase order (guide steps in brackets):
   1. `load_scheduled_events` [1-2]: apply events with `tick == state.tick`,
      in the stored schedule order, sorted by `(tick, edge id)`
   2. `apply_operator_commands` [3]
   3. `apply_automated_commands` [4]
   4. `apply_hazards` [5]
   5. `update_movement` [6]
   6. `update_workflows` [7]
   7. `update_victim_health` [8]
   8. `check_end_condition` [9]
   Guide step 10 (publish snapshot) happens outside the tick.
4. Ownership rule:
   - Everything materialized at scenario load, including road damage, belongs
     to `load_scheduled_events`. It uses no RNG at tick time.
   - `apply_hazards` owns only effects computed from live state during the
     run. It is an empty placeholder in the MVP.
5. Scheduled events run before commands, so commands see the post-event world.
6. No wall-clock time is used anywhere in the engine.

## Consequences
- One code path for all scheduled events, in one fixed order.
- Off-by-one: after step N, `state.tick == N` but tick N-1 was processed.
  `ScenarioConfig` enforces `tick <= maxTicks` on scheduled events, so the
  end condition must still process every validated event tick.
- Road damage docs must say "applied in the scheduled-events phase", not
  "tick phase 5".
- `load_scheduled_events` stays a placeholder until the loader materializes
  the schedule (KAN-86). Until then the damage generator exists but nothing
  applies its output at tick time.
- Replay of commands is untested until `commands/` exists.

## Alternatives considered
- Apply tick-0 damage at initialization: two paths for the same events, and
  tick-0 events bypass the ordering rule. Rejected.
- Road damage in `apply_hazards`: it is pre-generated, so it behaves as a
  scheduled event. Rejected.