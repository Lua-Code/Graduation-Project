from dataclasses import dataclass, field, replace
from enum import IntEnum, StrEnum

from drsim.shared.enums import (
    ErrorCode,
    EventType,
    IncidentType,
    VictimStatus,
)
from drsim.shared.schemas import Scalar


class Severity(IntEnum):
    """Illustrative injury severity. TEAM CONFIRMATION REQUIRED."""

    MINOR = 1
    SERIOUS = 2
    CRITICAL = 3


@dataclass(frozen=True)
class IncidentRules:
    """Versioned, configurable rules. All numbers are illustrative, not clinical.

    TEAM CONFIRMATION REQUIRED for every default below.
    """

    rule_version: str = "1.0"
    # Health points lost per tick, by severity.
    deterioration_per_tick: dict[Severity, float] = field(
        default_factory=lambda: {
            Severity.MINOR: 0.05,
            Severity.SERIOUS: 0.2,
            Severity.CRITICAL: 0.5,
        }
    )
    # Multiplier on deterioration while IN_TRANSIT (patient is being treated).
    transit_deterioration_factor: float = 0.5
    initial_health_by_severity: dict[Severity, float] = field(
        default_factory=lambda: {
            Severity.MINOR: 90.0,
            Severity.SERIOUS: 70.0,
            Severity.CRITICAL: 50.0,
        }
    )
    # Health state thresholds: >= stable_from is STABLE, >= injured_from is INJURED,
    # above death_threshold is CRITICAL, at or below death_threshold is DEAD.
    stable_from: float = 70.0
    injured_from: float = 30.0
    death_threshold: float = 0.0
    # Ticks a rescue unit must spend on scene before the victim is freed.
    rescue_duration_ticks: int = 6


DEFAULT_RULES = IncidentRules()


def scaled_rules(base: IncidentRules, factor: float, suffix: str) -> IncidentRules:
    """Copy of `base` with every deterioration rate multiplied by `factor`.

    The suffix is added to rule_version so results record which preset produced them.
    """
    return replace(
        base,
        rule_version=f"{base.rule_version}-{suffix}",
        deterioration_per_tick={
            severity: round(rate * factor, 6)
            for severity, rate in base.deterioration_per_tick.items()
        },
    )


# Sensitivity-analysis presets (architecture v2.1 section 4). The 0.5x / 1x / 2x
# multipliers are placeholders. TEAM CONFIRMATION REQUIRED.
SLOWER_RULES = scaled_rules(DEFAULT_RULES, 0.5, "slower")
NOMINAL_RULES = DEFAULT_RULES
FASTER_RULES = scaled_rules(DEFAULT_RULES, 2.0, "faster")

RULE_PRESETS: dict[str, IncidentRules] = {
    "slower": SLOWER_RULES,
    "nominal": NOMINAL_RULES,
    "faster": FASTER_RULES,
}


def rules_for_preset(name: str) -> IncidentRules:
    try:
        return RULE_PRESETS[name]
    except KeyError:
        valid = ", ".join(sorted(RULE_PRESETS))
        raise ValueError(f"Unknown rules preset '{name}'. Expected one of: {valid}") from None


@dataclass(frozen=True)
class Incident:
    """One incident has exactly one victim in the MVP. No stored status (derived)."""

    incident_id: str
    incident_type: IncidentType
    node_id: str  # routing uses the road node; x/y are display-only
    # removed x,y, node_id has x,y coordinates
    created_tick: int
    victim_ids: tuple[str, ...]  # to not break one-to-many relationship

    def __post_init__(self) -> None:
        if not self.victim_ids:
            raise ValueError(f"Incident {self.incident_id} must reference at least one victim")


@dataclass(frozen=True)
class Victim:
    victim_id: str
    incident_id: str
    severity: Severity
    health: float  # 0-100, illustrative
    status: VictimStatus = VictimStatus.TRAPPED
    rescue_progress_ticks: int = 0
    destination_hospital_id: str | None = None


class TaskStage(StrEnum):
    RESCUE = "rescue"
    TRANSPORT = "transport"


@dataclass(frozen=True)
class VictimAssignment:
    unit_id: str
    victim_id: str
    incident_id: str
    stage: TaskStage


class TransportRequestStatus(StrEnum):
    PENDING = "pending"
    ASSIGNED = "assigned"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class TransportRequest:
    victim_id: str
    incident_id: str
    created_tick: int
    status: TransportRequestStatus = TransportRequestStatus.PENDING

    @property
    def request_id(self) -> str:
        return f"transport:{self.victim_id}"


@dataclass(frozen=True)
class DomainEvent:
    """Event produced by a rule. The engine assigns eventId and tick."""

    type: EventType
    entity_id: str
    data: dict[str, Scalar] = field(default_factory=dict)


@dataclass(frozen=True)
class VictimTransition:
    victim: Victim
    events: tuple[DomainEvent, ...] = ()


class InvalidTransitionError(Exception):
    """Raised when a transition is illegal from the victim's current status."""

    code = ErrorCode.INVALID_STATE_TRANSITION

    def __init__(self, victim_id: str, status: VictimStatus, action: str) -> None:
        super().__init__(f"Cannot {action} for victim {victim_id} in status {status.value}")
        self.victim_id = victim_id
        self.status = status
        self.action = action
