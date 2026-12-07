UNIT_ARRIVED = "UNIT_ARRIVED_AT_SCENE"
RESCUE_DONE = "RESCUE_COMPLETED"
TRANSPORT_DONE = "TRANSPORT_COMPLETED"
VICTIM_DIED = "VICTIM_DECEASED"
COMMAND_RESULT = "COMMAND_RESULT"

# A finished run is a plain dictionary. Where each key comes from in the
# real contracts (src/drsim/shared/schemas.py):
#
#   run_id            <- runId (SimulationSnapshot / SimulationCommand)
#   scenario_id       <- ScenarioConfig.scenarioId
#   seed              <- ScenarioConfig.seed
#   rule_version      <- ScenarioConfig.ruleVersion
#   tick_seconds      <- ScenarioConfig.tickDurationSeconds
#   unit_count        <- len(ScenarioConfig.units)
#   incidents         <- ScenarioConfig.incidents   (NO createdTick yet!)
#   events            <- SimulationEventSummary list (eventId, tick, type, entityId, data)
#   strategy_id       <- Recommendation.strategyId
#   strategy_version  <- NOT in the contracts yet
#   state_hash        <- NOT in the contracts yet
#   stop_reason       <- NOT in the contracts yet (no RunSummary yet)
#   final_tick        <- last SimulationSnapshot.tick
#   unit_busy_ticks   <- NOT in the contracts yet
