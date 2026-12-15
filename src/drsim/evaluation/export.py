import csv
import json

INFO_COLUMNS = [
    "run_id",
    "scenario_id",
    "seed",
    "strategy_id",
    "strategy_version",
    "rule_version",
    "stop_reason",
    "final_tick",
    "state_hash",
]
SCORE_COLUMNS = [
    "total_incidents",
    "responded_count",
    "no_response_count",
    "mean_response_seconds",
    "p90_response_seconds",
    "rescued_count",
    "rescued_ratio",
    "transported_count",
    "transported_ratio",
    "deceased_count",
    "mortality_ratio",
    "unresolved_count",
    "unit_utilization",
    "commands_applied",
    "commands_rejected",
    "feasibility_rate",
    "rejections_by_code",
]
COLUMNS = INFO_COLUMNS + SCORE_COLUMNS


def make_row(run, metrics):
    """Join the run info and the scores into one flat dictionary."""
    row = {}
    for name in INFO_COLUMNS:
        row[name] = run[name]
    for name in SCORE_COLUMNS:
        row[name] = metrics[name]
    return row


def save_json(path, run, metrics):
    row = make_row(run, metrics)
    with open(path, "w") as f:
        json.dump(row, f, indent=2, sort_keys=True)


def save_csv(path, rows):
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            row = dict(row)
            # A dictionary can't live in one CSV cell, so turn it into text.
            row["rejections_by_code"] = json.dumps(row["rejections_by_code"])
            writer.writerow(row)


# Saves the scores to a JSON file or a CSV file.
# Every row also stores seed, versions and hash so anyone can repeat the run.
