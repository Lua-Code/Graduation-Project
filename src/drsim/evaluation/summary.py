def build_summary_dict(run, metrics):
    return {
        "schemaVersion": "1.0",
        "runId": run["run_id"],
        "scenarioId": run["scenario_id"],
        "seed": run["seed"],
        "strategyId": run["strategy_id"],
        "strategyVersion": run["strategy_version"],
        "ruleVersion": run["rule_version"],
        "stopReason": run["stop_reason"],
        "finalTick": run["final_tick"],
        "stateHash": run["state_hash"],
        "wallClockMs": run.get("wall_clock_ms"),
        "metrics": {
            "schemaVersion": "1.0",
            "totalIncidents": metrics["total_incidents"],
            "respondedCount": metrics["responded_count"],
            "noResponseCount": metrics["no_response_count"],
            "meanResponseSeconds": metrics["mean_response_seconds"],
            "p90ResponseSeconds": metrics["p90_response_seconds"],
            "rescuedCount": metrics["rescued_count"],
            "rescuedRatio": metrics["rescued_ratio"],
            "transportedCount": metrics["transported_count"],
            "transportedRatio": metrics["transported_ratio"],
            "deceasedCount": metrics["deceased_count"],
            "mortalityRatio": metrics["mortality_ratio"],
            "unresolvedCount": metrics["unresolved_count"],
            "unitUtilization": metrics["unit_utilization"],
            "commandsApplied": metrics["commands_applied"],
            "commandsRejected": metrics["commands_rejected"],
            "feasibilityRate": metrics["feasibility_rate"],
            "rejectionsByCode": metrics["rejections_by_code"],
        },
    }


def build_run_summary(run, metrics):
    # Imported here so this file can be read/tested without the shared package.
    from drsim.shared.schemas import RunSummary

    return RunSummary.model_validate(build_summary_dict(run, metrics))


# Turns my simple dictionaries into the shared RunSummary contract.
#   build_summary_dict()  -> plain dictionary with the contract's camelCase names
#   build_run_summary()   -> the same, checked by Pydantic (RunSummary)
