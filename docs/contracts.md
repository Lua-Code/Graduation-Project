
# Shared Contracts

## Purpose

These contracts define the data exchanged between the simulation engine, API, AI/optimization modules, and frontend.

The goal is to agree on the shape of the data before the team builds modules independently.

## Current Contract Models

### ScenarioConfig

Defines the initial configuration for a simulation scenario.

Key fields:
- `schemaVersion`: version of the scenario format
- `scenarioId`: unique scenario identifier
- `seed`: random seed used for reproducible runs
- `mapId`: identifier of the map used by the scenario
- `tickDurationSeconds`: simulated duration of one tick
- `maxTicks`: maximum number of ticks
- `earthquake`: earthquake-specific configuration
- `units`: the units available
- `incidents`: the incidents to occur in the scenario

The current MVP uses a synthetic earthquake scenario.

### SimulationCommand

Represents a requested change to a running simulation.

Key fields:
- `commandId`: unique identifier for the command
- `runId`: simulation run receiving the command
- `source`: `operator`, `ai`, or `system`
- `type`: requested operation
- `payload`: data required for that operation

Currently supported command types:
- `assign_unit`
- `unassign_unit`
- `reassign_unit`

Assignment and reassignment require both `unitId` and `incidentId`. Unassignment requires `unitId`.

A valid schema does not guarantee that a command can be executed. The engine must still check the current simulation state, including unit availability and incident status.

### CommandResult

Describes the outcome or current status of a command.

Key fields:
- `commandId`: command being reported
- `status`: command processing status
- `appliedAtTick`: tick where the command was applied, when applicable
- `reasonCode`: machine-readable reason for rejection or failure
- `reasonMessage`: readable explanation

An applied command must include `appliedAtTick`. Rejected, expired, and failed commands must include a reason code.

### SimulationSnapshot

Represents a read-only view of the simulation at a particular tick.

It contains:
- Run ID, tick, simulated time, and run status
- Unit summaries
- Incident summaries
- Victim summaries
- Recent simulation events

The snapshot is intended for consumers such as the frontend and monitoring tools. Consumers should not directly modify the engine's canonical state.

## Shared Rules

- IDs are non-empty strings.
- Tick counts and elapsed simulated time cannot be negative.
- Unit, incident, and victim status values use the shared enums.
- Contract models reject unexpected fields.
- Contract models are immutable after creation.
- Serialized field names use camelCase.
- Schema validation checks data shape; engine validation checks whether an operation is valid in the current simulation state.

## Current Limitations

- The scenario schema currently defines an earthquake configuration only.
- The example coordinates are synthetic map coordinates, not latitude and longitude.
- Victim health is an illustrative simulation value, not a clinical assessment.
- Routing feasibility and resource capability must be checked by the engine; the schemas alone cannot establish them.
- The current contracts do not yet define the complete lifecycle of AI recommendations or approval decisions.

## Decisions to Confirm With the Team

1. Are the command types and command payloads sufficient for the first vertical slice?
2. Should reassignment be a separate command or an assignment operation that replaces an existing assignment?
3. Which unit types, incident types, and capabilities belong in the MVP?
4. Should snapshots contain all entities or support partial/delta updates later?
5. Which fields are mandatory in the first vertical slice, and which can be deferred?
6. What Python version and dependency-management approach will the repository standardize on?

## Contract Change Process

When changing a shared contract:

1. Update the Pydantic model.
2. Update or add a contract test.
3. Update the example JSON files.
4. Update this document.
5. Mention the change in the pull request so dependent modules can adapt.

### Unit entities

Scenario units may set `capabilities` and `availableFromTick` (default 0).
Omitted capabilities default to rescue for rescue units, transport for ambulances,
and an empty list for fire units. An explicit empty list grants no task capability.
Dispatch can call `unit.is_available(tick, capability)` to check current status,
assignment, movement, availability tick and the requested capability.

The engine stores the value returned by a unit transition. During edge traversal
`node_id` is the last reached road node. Movement records the edge ID, destination
node, elapsed ticks and total traversal ticks. Edge entry uses live passability
and the scenario travel-time multiplier. Arrival commits the destination node and
clears traversal. Recovery to available clears the assignment and traversal at
the last reached node.

### Assignment lifecycle

For incidents with one victim, `assign_unit` still takes only `unitId` and
`incidentId`. The incident identifies the victim. A trapped victim requires a
rescue assignment, and a victim awaiting transport requires a transport
assignment. Each task requires the corresponding unit capability. Assignment
requests for incidents with multiple victims return `INVALID_PAYLOAD`.

The read-only assignment validator returns one primary error. Its check order
is unit ID, incident ID, victim association, terminal victim state, active
assignment conflicts, actionable workflow stage, unit availability, task
capability, then road reachability to the incident using live edge states.
Transport destination selection is handled when planning the trip to a hospital.

An accepted assignment creates an active record with its stable ID, unit,
incident, victim, task and assignment tick. The engine applies the unit
transition together with the assignment after revalidation. Active assignments
can end as completed, cancelled or failed. Completion follows the corresponding
victim workflow transition. Ending an assignment releases the unit and records
the end tick. Terminal records remain in run state for audit and evaluation.
