"""Rule-based victim triage for the AI module (KAN-40).

SIMULATOR RULE, NOT CLINICAL GUIDANCE. Every number here is an illustrative
simulation value. Nothing in this module is medical advice.

What it does
------------
Ranks the victims who still need help, most urgent first, and gives each one
a short reason in plain English. Strategies and the UI can use the ranking to
explain why one victim comes before another.

Inputs (all read through StrategyContext, nothing else)
-------------------------------------------------------
- ``context.tick``: the current tick.
- ``context.get_victims()``: victim_id, incident_id, status, health_state and
  current health of every victim.
- ``context.get_incidents()``: the incident's ``priority`` (1-5) and its
  ``created_tick``.

Rules, applied in this order
----------------------------
1. Only victims who still need help are ranked: TRAPPED or AWAITING_TRANSPORT.
   Victims who are IN_TRANSIT, AT_HOSPITAL or DEAD are left out.
2. Higher incident priority first. This is the simulation's own priority
   (owned by Module D, severity plus a health bump). It is used as given and
   is never recomputed here, so there is one source of truth for priority.
3. Lower current health first.
4. Longer waiting time first: current tick minus the incident's created_tick.
5. Smaller victim ID first, so the order is always the same.

Assumptions
-----------
- Every victim's incident_id refers to an incident in ``get_incidents()``.
  If not, a ValueError is raised instead of guessing.
- Only current information is used. Severity, future health and how long a
  rescue will take are hidden from the AI module, and nothing is predicted.
- The result does not depend on the order the context returns victims in.
"""

from dataclasses import dataclass

from drsim.ai.strategies.base import IncidentView, StrategyContext, VictimView
from drsim.shared.enums import VictimHealth, VictimStatus

TRIAGE_RULE_VERSION = "1.0"

# Victims in these states still need a unit. Everyone else is left out.
ACTIONABLE_VICTIM_STATUSES = frozenset({VictimStatus.TRAPPED, VictimStatus.AWAITING_TRANSPORT})


@dataclass(frozen=True)
class TriageEntry:
    """One ranked victim and the facts used to rank it."""

    rank: int  # 1 = most urgent
    victim_id: str
    incident_id: str
    priority: int
    health: float
    health_state: VictimHealth
    wait_ticks: int
    reason: str


def is_actionable_victim(victim: VictimView) -> bool:
    """True if the victim still needs help (trapped or awaiting transport)."""
    return victim.status in ACTIONABLE_VICTIM_STATUSES


def wait_ticks(incident: IncidentView, current_tick: int) -> int:
    """Ticks since the incident was created. Never negative."""
    return max(0, current_tick - incident.created_tick)


def triage_sort_key(
    priority: int, health: float, waited: int, victim_id: str
) -> tuple[int, float, int, str]:
    """Sort ascending: higher priority, then lower health, then longer wait, then smaller ID."""
    return (-priority, health, -waited, victim_id)


def explain(victim: VictimView, priority: int, waited: int) -> str:
    """Plain-English reason for a victim's place in the ranking."""
    return (
        f"{victim.victim_id} ({victim.incident_id}): priority {priority}, "
        f"health {victim.health:g} ({victim.health_state.value}), "
        f"waiting {waited} ticks, {victim.status.value}"
    )


def triage_victims(context: StrategyContext) -> tuple[TriageEntry, ...]:
    """Rank the victims who still need help, most urgent first.

    Reads only the StrategyContext views and changes nothing. See the module
    docstring for the rules. Returns an empty tuple when nobody needs help.
    """
    incidents = {incident.incident_id: incident for incident in context.get_incidents()}
    tick = context.tick

    rows: list[tuple[tuple[int, float, int, str], VictimView, int, int]] = []
    for victim in context.get_victims():
        if not is_actionable_victim(victim):
            continue
        incident = incidents.get(victim.incident_id)
        if incident is None:
            raise ValueError(
                f"Victim {victim.victim_id} refers to unknown incident {victim.incident_id}"
            )
        waited = wait_ticks(incident, tick)
        key = triage_sort_key(incident.priority, victim.health, waited, victim.victim_id)
        rows.append((key, victim, incident.priority, waited))

    rows.sort(key=lambda row: row[0])

    return tuple(
        TriageEntry(
            rank=rank,
            victim_id=victim.victim_id,
            incident_id=victim.incident_id,
            priority=priority,
            health=victim.health,
            health_state=victim.health_state,
            wait_ticks=waited,
            reason=explain(victim, priority, waited),
        )
        for rank, (_, victim, priority, waited) in enumerate(rows, start=1)
    )
