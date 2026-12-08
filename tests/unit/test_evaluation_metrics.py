import json
import os
import tempfile

from drsim.evaluation.export import COLUMNS, make_row, save_csv, save_json
from drsim.evaluation.metrics import compute_metrics, percentile


def ev(event_id, tick, kind, incident=None, payload=None):
    return {
        "event_id": event_id,
        "tick": tick,
        "type": kind,
        "incident_id": incident,
        "payload": payload or {},
    }


def make_run():
    return {
        "run_id": "run-1",
        "scenario_id": "quake-small",
        "seed": 42,
        "strategy_id": "nearest-unit",
        "strategy_version": "0.1",
        "rule_version": "1.0",
        "stop_reason": "max_ticks",
        "final_tick": 10,
        "state_hash": "abc123",
        "tick_seconds": 10,
        "unit_count": 2,
        "unit_busy_ticks": {"U1": 8, "U2": 4},
        "incidents": [
            {"incident_id": "inc-1", "created_tick": 0},
            {"incident_id": "inc-2", "created_tick": 2},
            {"incident_id": "inc-3", "created_tick": 5},
        ],
        "events": [
            ev(1, 4, "UNIT_ARRIVED_AT_SCENE", "inc-1"),
            ev(2, 5, "RESCUE_COMPLETED", "inc-1"),
            ev(3, 8, "TRANSPORT_COMPLETED", "inc-1"),
            ev(4, 9, "UNIT_ARRIVED_AT_SCENE", "inc-2"),
            ev(5, 10, "RESCUE_COMPLETED", "inc-2"),
            ev(6, 9, "VICTIM_DECEASED", "inc-3"),
            ev(7, 1, "COMMAND_RESULT", None, {"status": "applied"}),
            ev(8, 2, "COMMAND_RESULT", None, {"status": "applied"}),
            ev(9, 3, "COMMAND_RESULT", None, {"status": "applied"}),
            ev(
                10,
                3,
                "COMMAND_RESULT",
                None,
                {"status": "rejected", "reasonCode": "ROUTE_INFEASIBLE"},
            ),
        ],
    }


def test_hand_calculated_numbers():
    m = compute_metrics(make_run())
    assert m["mean_response_seconds"] == 55
    assert m["p90_response_seconds"] == 70
    assert m["responded_count"] == 2
    assert m["no_response_count"] == 1
    assert m["rescued_count"] == 2
    assert m["transported_count"] == 1
    assert m["deceased_count"] == 1
    assert m["unresolved_count"] == 1
    assert abs(m["unit_utilization"] - 0.6) < 1e-9
    assert abs(m["feasibility_rate"] - 0.75) < 1e-9
    assert m["rejections_by_code"] == {"ROUTE_INFEASIBLE": 1}


def test_event_order_does_not_matter():
    run = make_run()
    reversed_run = make_run()
    reversed_run["events"].reverse()
    assert compute_metrics(run) == compute_metrics(reversed_run)


def test_empty_run_does_not_crash():
    run = make_run()
    run["incidents"] = []
    run["events"] = []
    run["unit_count"] = 0
    run["unit_busy_ticks"] = {}
    m = compute_metrics(run)
    assert m["mean_response_seconds"] is None
    assert m["feasibility_rate"] is None


def test_unknown_incident_is_ignored():
    run = make_run()
    run["events"].append(ev(11, 6, "RESCUE_COMPLETED", "inc-does-not-exist"))
    assert compute_metrics(run)["rescued_count"] == 2


def test_percentile():
    assert percentile([], 90) is None
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 90) == 9


def test_export_files():
    run = make_run()
    m = compute_metrics(run)
    folder = tempfile.mkdtemp()
    a = os.path.join(folder, "a.json")
    b = os.path.join(folder, "b.json")
    save_json(a, run, m)
    save_json(b, run, m)
    assert open(a).read() == open(b).read()  # same run -> same file
    data = json.load(open(a))
    assert data["seed"] == 42
    assert data["state_hash"] == "abc123"

    csv_path = os.path.join(folder, "runs.csv")
    save_csv(csv_path, [make_row(run, m)])
    first_line = open(csv_path).readline().strip()
    assert first_line == ",".join(COLUMNS)


if __name__ == "__main__":
    test_hand_calculated_numbers()
    test_event_order_does_not_matter()
    test_empty_run_does_not_crash()
    test_unknown_incident_is_ignored()
    test_percentile()
    test_export_files()
    print("All tests passed")


# Checks the code against a tiny example that I calculated BY HAND.
#
# Example: 3 incidents, 2 units, 10 ticks, 10 seconds per tick.
#   inc-1: created tick 0, unit arrives tick 4 (40 s), rescued, transported
#   inc-2: created tick 2, unit arrives tick 9 (70 s), rescued only
#   inc-3: created tick 5, nobody came, victim died
#
# Answers by hand:
#   mean response = (40 + 70) / 2 = 55
#   P90 (2 values) = 70
#   utilization = (8 + 4) / (10 * 2) = 0.6
#   feasibility = 3 / (3 + 1) = 0.75
#
# Run from the project root:  PYTHONPATH=src python tests/unit/test_evaluation_metrics.py
# (or just: pytest, if the repo uses it)
