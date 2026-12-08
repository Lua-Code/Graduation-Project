# World, Scenario & Damage (Module B)

Road graph, travel times, routing and earthquake road damage. Code lives in
`src/drsim/simulation/world/`. All functions here are pure: they read the map and the
current edge states and never modify simulation state. The engine owns
`SimulationState.edge_states` and applies changes.

## Road graph and travel time (`graph.py`)

- Vehicles move only on the road graph. Incidents and hospitals sit on road nodes.
- Edge travel time in ticks = `ceil(lengthMeters / speedMetersPerSecond / tickDurationSeconds)`,
  minimum 1 tick (D13, D14). Example: 800 m at 13.9 m/s = 57.6 s = 6 ticks.
- `BLOCKED` edges are never used. `DEGRADED` edges take `ScenarioConfig.degradedTravelMultiplier`
  times as long, 2.0 by default ([ADR-0002](adr/0002-degraded-road-travel-multiplier.md)).
  Every routing function takes it as the keyword argument `degraded_multiplier`; callers
  should pass the scenario's value.
- Tie-break between equal-cost routes: fewest ticks, then lexicographically smallest
  node-ID path, then smallest edge-ID path. Routes never depend on map file order.

| Function | Caller | Purpose |
|---|---|---|
| `RoadGraph.from_map(map_def)` | all | Build static topology once |
| `edge_travel_ticks(edge, state, tick_seconds)` | engine | Ticks for one edge, `None` if blocked |
| `shortest_route(graph, edge_states, a, b, tick_seconds)` | engine, incidents | `Route` or `None` |
| `is_reachable(...)` | dispatch | Backs `ROUTE_INFEASIBLE` |
| `travel_ticks_matrix(graph, edge_states, origins, destinations, tick_seconds)` | AI | Travel-time matrix |

## Earthquake road damage (`hazards/road_damage.py`)

**Illustrative rule, not physics.** Parameters are not calibrated to real earthquakes.

Rule `road-damage-1.0` (parameters in `RoadDamageRule`, all **provisional**):

1. Affected radius = `300 m × (magnitude − 4.0)`; magnitude 6.5 gives 750 m.
2. `closeness = 1 − distance / radius` (0 outside), using the shortest distance from the
   epicentre to the road segment.
3. Damage probability `p = initialDamageScale × closeness`. One draw `u`:
   `u < 0.4·p` → `BLOCKED`, `u < p` → `DEGRADED`, otherwise undamaged.
4. A road that drew damage in step 3 and is `DEGRADED` after tick 0 collapses to
   `BLOCKED` with probability 0.25, at a tick drawn uniformly from 30–180 (5–30
   simulated minutes). Secondary collapse only applies to roads that drew damage: a road
   that is `DEGRADED` in the map but drew no damage never collapses.

Determinism:

- `generate_road_damage_schedule(scenario, map_def, rule)` is a generator; the loader
  calls it once B2 lands. It returns a fixed `RoadDamageSchedule`. Ticks only read it
  (D3, D8).
- It uses its own RNG seeded from `"{seed}:road-damage"`, so other random draws (for
  example victim health) never change road damage, and it does not depend on
  `PYTHONHASHSEED`.
- Edges are processed in sorted ID order and each consumes exactly three draws.
- Damage only worsens a road; it never repairs one.

### Engine integration (scheduled-events phase, ADR-0003)

Road damage is applied in the scheduled-events phase (`load_scheduled_events`,
[ADR-0003](adr/0003-tick-phases.md)), not in `apply_hazards`: it is generated before the
run, so it is a scheduled event, not a hazard computed from live state.

```python
changes = road_changes_at(schedule, state.edge_states, state.tick)
for change in changes:  # already in stable edge-ID order
    state.edge_states[change.edge_id] = change.new_state
    # record EventType.EDGE_STATE_CHANGED with change.edge_id, old/new state, cause
```

Tick-0 damage is applied in the first scheduled-events phase, before commands, so
commands, routing and movement in the same tick see the new road states.

## Open items (need team agreement)

- B2: the loader should call `generate_road_damage_schedule` and store the result in
  `ScenarioConfig.scheduledEvents` (with `ruleVersion`). Until then the schedule is not
  part of the loaded scenario.
- All damage-rule parameters are placeholders. (The degraded travel multiplier is decided
  in ADR-0002: a scenario setting with a default of 2.0.)
