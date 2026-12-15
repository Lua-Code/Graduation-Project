# 0005 - Evaluation metrics and run summary contract

- **Status:** Proposed (needs team approval)
- **Date:** 2026-12-07
- **Owner:** Evaluation (Ahmed)
- **Jira:** KAM-68

## Context

We need to compare strategies (heuristic vs optimizer) fairly. That needs one
agreed set of metrics, calculated the same way for every run, and one shared
format for the results so the API, the batch runner and reports can all use it.

The Evaluation module only reads a finished run. It never changes simulation
state.

## Decision

### 1. Metric definitions

| Metric | Definition |
| --- | --- |
| Response time | Ticks from the incident's creation to the FIRST unit arriving on scene, multiplied by `tickDurationSeconds`. |
| Mean and P90 response | Calculated only over incidents that got a response. P90 uses the nearest-rank method. |
| No response | Incidents never reached are counted in `noResponseCount`. They are not dropped silently. |
| Rescued / transported / deceased | Number of incidents with a rescue-completed, transport-completed or victim-deceased event. |
| Unresolved | Incidents that are neither transported nor deceased at the end of the run. A victim who was rescued but not yet transported is unresolved. |
| Ratios | Counts divided by total incidents, stored as a value from 0 to 1 (not a percentage). |
| Mortality ratio | Deceased divided by total incidents. It comes from the illustrative health model and is not a real-world forecast. |
| Unit utilization | Total busy unit-ticks divided by (`finalTick` x number of units). |
| Feasibility rate | Applied commands divided by (applied + rejected commands). |
| Rejections by code | Count of rejected commands per `ErrorCode`. |

If a denominator is zero (for example no incidents), the value is `None`, not 0.

### 2. Rules for the calculation

- Events are sorted by (tick, event id) before reading, so the result never
  depends on input order.
- Events about incidents that are not in the scenario are ignored.
- Strategy runtime is recorded separately as `wallClockMs`. It is wall-clock
  time, not simulated time, and it is not mixed into the outcome metrics.
- The same run always gives the same metrics and the same export file.

### 3. Shared contract

`RunMetrics` and `RunSummary` are added at the END of
`src/drsim/shared/schemas.py` (schema version `1.0`). The change is additive:
no existing model was modified.

- `RunMetrics` validates that counts add up (responded + no response = total,
  no count above total, rejections by code add up to rejected commands).
- `RunSummary` carries run id, scenario id, seed, strategy id and version, rule
  version, stop reason, final tick, state hash, `wallClockMs` and the metrics.

### 4. Export

Results are saved as JSON or CSV. Every row includes the seed, scenario,
strategy version, rule version and state hash so a run can be repeated and
checked.

## Alternatives considered

- **Response time ends at rescue completed** instead of first arrival. This
  measures the whole rescue, but mixes travel time with rescue duration. It can
  be added later as a second metric.
- **Percentages (0 to 100) instead of ratios (0 to 1).** Ratios are easier to
  validate and compute with. The UI can format them as percentages.
- **Counting unreached incidents as the maximum response time.** This would
  hide how many were missed, so they are counted separately instead.

## Consequences

- Strategies are compared on identical definitions.
- The formulas are fixed once approved. Changing one later needs a new ADR and
  an update to the tests that check hand-calculated values.

## Open questions (need the team)

1. `IncidentSpec` has no `createdTick`. Response time needs it. Do all
   incidents start at tick 0, or will there be a creation event?
2. `IncidentSpec` has `victimCount`, but the architecture page says one victim
   per incident. Which is final? The ratios above assume one victim per incident.
3. Real `EventType` names for arrival, rescue complete, transport complete and
   death. The names in `evaluation/event_names.py` are provisional.
4. Where do `stateHash`, `strategyVersion`, `stopReason` and unit busy time
   come from?
5. Definition of a "completed run" and the stop policy.