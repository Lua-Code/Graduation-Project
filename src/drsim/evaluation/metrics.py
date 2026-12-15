import math

from drsim.evaluation.event_names import (
    COMMAND_RESULT,
    RESCUE_DONE,
    TRANSPORT_DONE,
    UNIT_ARRIVED,
    VICTIM_DIED,
)


def percentile(values, pct):
    """Nearest-rank percentile. Example: percentile([40, 70], 90) -> 70"""
    if len(values) == 0:
        return None
    values = sorted(values)
    position = math.ceil(pct * len(values) / 100)
    if position < 1:
        position = 1
    return values[position - 1]


def divide(a, b):
    """a / b, but gives None (instead of an error) when b is 0."""
    if b == 0:
        return None
    return a / b


def compute_metrics(run):
    # 1) Put events in a fixed order so the result is always the same.
    events = sorted(run["events"], key=lambda e: (e["tick"], e["event_id"]))

    # 2) Remember when each incident was created.
    created = {}
    for incident in run["incidents"]:
        created[incident["incident_id"]] = incident["created_tick"]

    # 3) Empty boxes to fill while we read the events.
    first_arrival = {}  # incident -> tick of the FIRST unit that arrived
    rescued = set()  # incidents where rescue finished
    transported = set()  # incidents where transport finished
    died = set()  # incidents where the victim died
    applied = 0
    rejected = 0
    rejections_by_code = {}

    # 4) Read every event once.
    for e in events:
        kind = e["type"]
        incident = e.get("incident_id")

        if kind == UNIT_ARRIVED:
            if incident in created and incident not in first_arrival:
                first_arrival[incident] = e["tick"]
        elif kind == RESCUE_DONE:
            if incident in created:
                rescued.add(incident)
        elif kind == TRANSPORT_DONE:
            if incident in created:
                transported.add(incident)
        elif kind == VICTIM_DIED:
            if incident in created:
                died.add(incident)
        elif kind == COMMAND_RESULT:
            status = e["payload"].get("status")
            if status == "applied":
                applied += 1
            elif status == "rejected":
                rejected += 1
                code = e["payload"].get("reasonCode", "UNKNOWN")
                rejections_by_code[code] = rejections_by_code.get(code, 0) + 1

    # 5) Response time in seconds = (arrival tick - created tick) * seconds per tick.
    response_seconds = []
    for incident, arrival_tick in first_arrival.items():
        ticks = arrival_tick - created[incident]
        response_seconds.append(ticks * run["tick_seconds"])

    # 6) Unresolved = not transported and not dead.
    unresolved = 0
    for incident in created:
        if incident not in transported and incident not in died:
            unresolved += 1

    total = len(created)
    busy_total = sum(run["unit_busy_ticks"].values())

    # 7) Return all scores in one dictionary.
    return {
        "total_incidents": total,
        "responded_count": len(response_seconds),
        "no_response_count": total - len(response_seconds),
        "mean_response_seconds": divide(sum(response_seconds), len(response_seconds)),
        "p90_response_seconds": percentile(response_seconds, 90),
        "rescued_count": len(rescued),
        "rescued_ratio": divide(len(rescued), total),
        "transported_count": len(transported),
        "transported_ratio": divide(len(transported), total),
        "deceased_count": len(died),
        "mortality_ratio": divide(len(died), total),
        "unresolved_count": unresolved,
        "unit_utilization": divide(busy_total, run["final_tick"] * run["unit_count"]),
        "commands_applied": applied,
        "commands_rejected": rejected,
        "feasibility_rate": divide(applied, applied + rejected),
        "rejections_by_code": rejections_by_code,
    }


# Reads one finished run and calculates the scores.
# It only READS the run. It never changes it.
