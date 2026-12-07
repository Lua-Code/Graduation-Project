from drsim.evaluation.metrics import compute_metrics
from drsim.evaluation.summary import build_summary_dict


def ev(event_id, tick, kind, incident=None, payload=None):
    return {
        "event_id": event_id,
        "tick": tick,
        "type": kind,
        "incident_id": incident,
        "payload": payload or {},
    }


def make_small_run():
    return {
        "run_id": "run-1",
        "scenario_id": "quake-small",
        "seed": 7,
        "strategy_id": "nearest-unit",
        "strategy_version": "0.1",
        "rule_version": "mvp-1.0",
        "stop_reason": "max_ticks",
        "final_tick": 10,
        "state_hash": "h1",
        "tick_seconds": 10,
        "unit_count": 1,
        "unit_busy_ticks": {"U1": 5},
        "wall_clock_ms": 2.5,
        "incidents": [{"incident_id": "inc-1", "created_tick": 0}],
        "events": [
            ev(1, 3, "UNIT_ARRIVED_AT_SCENE", "inc-1"),
            ev(2, 5, "RESCUE_COMPLETED", "inc-1"),
            ev(3, 8, "TRANSPORT_COMPLETED", "inc-1"),
            ev(4, 1, "COMMAND_RESULT", None, {"status": "applied"}),
        ],
    }


def test_summary_dict_values():
    run = make_small_run()
    d = build_summary_dict(run, compute_metrics(run))
    m = d["metrics"]
    assert d["runId"] == "run-1" and d["seed"] == 7
    assert d["strategyVersion"] == "0.1" and d["stateHash"] == "h1"
    assert d["wallClockMs"] == 2.5
    assert m["meanResponseSeconds"] == 30 and m["p90ResponseSeconds"] == 30
    assert m["rescuedRatio"] == 1.0 and m["transportedRatio"] == 1.0
    assert m["mortalityRatio"] == 0.0 and m["unresolvedCount"] == 0
    assert m["unitUtilization"] == 0.5 and m["feasibilityRate"] == 1.0


if __name__ == "__main__":
    test_summary_dict_values()
    print("All tests passed")


# Small example, calculated by hand:
#   1 incident created at tick 0, unit arrives tick 3 (30 s), rescued, transported
#   1 unit busy 5 of 10 ticks -> utilization 0.5
#   1 command applied -> feasibility 1.0
#
# Run: PYTHONPATH=src python tests/unit/test_evaluation_summary.py