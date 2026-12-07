import math
from dataclasses import dataclass

from drsim.ai.strategies.base import StrategyContext, VictimView
from drsim.shared.enums import VictimStatus

LOOKAHEAD_RULE_VERSION = "1.0"
DEFAULT_HORIZON_TICKS = 60  # 10 simulated minutes at 10 s per tick

# Victims in these states still lose health. AT_HOSPITAL and DEAD do not.
DETERIORATING_STATUSES = frozenset(
    {VictimStatus.TRAPPED, VictimStatus.AWAITING_TRANSPORT, VictimStatus.IN_TRANSIT}
)

# The simulation rounds health to 6 decimals each tick. 
_DECIMALS = 6


@dataclass(frozen=True)
class LookaheadAssumptions:
    """The documented health rule the lookahead relies on."""

    incident_rule_version: str = "1.0"
    fastest_loss_per_tick: float = 0.5  # critical severity
    slowest_loss_per_tick: float = 0.05  # minor severity
    transit_factor: float = 0.5  # loss is multiplied by this while IN_TRANSIT
    critical_below: float = 30.0  # health below this is CRITICAL

    def __post_init__(self) -> None:
        if not 0 < self.slowest_loss_per_tick <= self.fastest_loss_per_tick:
            raise ValueError("Need 0 < slowest_loss_per_tick <= fastest_loss_per_tick")
        if not 0 < self.transit_factor <= 1:
            raise ValueError("transit_factor must be in (0, 1]")
        if self.critical_below <= 0:
            raise ValueError("critical_below must be positive")


DEFAULT_ASSUMPTIONS = LookaheadAssumptions()


@dataclass(frozen=True)
class VictimLookahead:
    """Rule-based lookahead for one victim. Tick counts are relative to now."""

    victim_id: str
    incident_id: str
    status: VictimStatus
    health: float
    ticks_to_critical_earliest: int  
    ticks_to_critical_latest: int
    ticks_to_death_earliest: int
    ticks_to_death_latest: int
    at_risk_within_horizon: bool  # death possible within the horizon
    reason: str


def ticks_until_below(health: float, threshold: float, loss_per_tick: float) -> int:
    """Health updates until health is strictly below ``threshold``. 0 if it already is."""
    if health < threshold:
        return 0
    return math.floor(round((health - threshold) / loss_per_tick, _DECIMALS)) + 1


def ticks_until_zero(health: float, loss_per_tick: float) -> int:
    """Health updates until health reaches 0. 0 if it already has."""
    if health <= 0:
        return 0
    return math.ceil(round(health / loss_per_tick, _DECIMALS))


def loss_range(status: VictimStatus, assumptions: LookaheadAssumptions) -> tuple[float, float]:
    """(fastest, slowest) health loss per tick for a victim in this status."""
    factor = assumptions.transit_factor if status == VictimStatus.IN_TRANSIT else 1.0
    return (
        assumptions.fastest_loss_per_tick * factor,
        assumptions.slowest_loss_per_tick * factor,
    )


def explain(
    victim: VictimView,
    crit: tuple[int, int],
    death: tuple[int, int],
    at_risk: bool,
    horizon_ticks: int,
) -> str:
    """Plain-English summary of one victim's lookahead."""
    critical_part = "already critical" if crit[1] == 0 else f"critical in {crit[0]}-{crit[1]} ticks"
    risk_part = (
        f"AT RISK: could die within {horizon_ticks} ticks"
        if at_risk
        else f"cannot die within {horizon_ticks} ticks"
    )
    return (
        f"{victim.victim_id} ({victim.incident_id}): health {victim.health:g}, "
        f"{victim.status.value}, {critical_part}, death in {death[0]}-{death[1]} ticks "
        f"if nothing changes; {risk_part}"
    )


def lookahead_victim(
    victim: VictimView,
    horizon_ticks: int = DEFAULT_HORIZON_TICKS,
    assumptions: LookaheadAssumptions = DEFAULT_ASSUMPTIONS,
) -> VictimLookahead:
    """Rule-based lookahead for one deteriorating victim."""
    if victim.status not in DETERIORATING_STATUSES:
        raise ValueError(
            f"Victim {victim.victim_id} is {victim.status.value} and no longer loses health"
        )
    fastest, slowest = loss_range(victim.status, assumptions)
    threshold = assumptions.critical_below
    crit = (
        ticks_until_below(victim.health, threshold, fastest),
        ticks_until_below(victim.health, threshold, slowest),
    )
    death = (ticks_until_zero(victim.health, fastest), ticks_until_zero(victim.health, slowest))
    at_risk = death[0] <= horizon_ticks
    return VictimLookahead(
        victim_id=victim.victim_id,
        incident_id=victim.incident_id,
        status=victim.status,
        health=victim.health,
        ticks_to_critical_earliest=crit[0],
        ticks_to_critical_latest=crit[1],
        ticks_to_death_earliest=death[0],
        ticks_to_death_latest=death[1],
        at_risk_within_horizon=at_risk,
        reason=explain(victim, crit, death, at_risk, horizon_ticks),
    )


def lookahead_victims(
    context: StrategyContext,
    horizon_ticks: int = DEFAULT_HORIZON_TICKS,
    assumptions: LookaheadAssumptions = DEFAULT_ASSUMPTIONS,
) -> tuple[VictimLookahead, ...]:
    """Rule-based lookahead for every victim still losing health.

    Reads only ``context.get_victims()`` and changes nothing. Sorted by earliest
    possible death, then lower health, then victim ID, so the order never
    depends on the order the context returns victims in.
    """
    if horizon_ticks < 0:
        raise ValueError("horizon_ticks must not be negative")
    entries = [
        lookahead_victim(victim, horizon_ticks, assumptions)
        for victim in context.get_victims()
        if victim.status in DETERIORATING_STATUSES
    ]
    entries.sort(key=lambda e: (e.ticks_to_death_earliest, e.health, e.victim_id))
    return tuple(entries)
