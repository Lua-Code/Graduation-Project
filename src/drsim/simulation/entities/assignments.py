from dataclasses import dataclass, replace
from enum import StrEnum

from drsim.shared.enums import AssignmentStatus


class AssignmentTask(StrEnum):
    RESCUE = "rescue"
    TRANSPORT = "transport"


TERMINAL_ASSIGNMENT_STATUSES = frozenset(
    {AssignmentStatus.COMPLETED, AssignmentStatus.CANCELLED, AssignmentStatus.FAILED}
)


@dataclass(frozen=True)
class Assignment:
    """A unit's commitment to one victim and one workflow stage."""

    assignment_id: str
    unit_id: str
    incident_id: str
    victim_id: str
    task: AssignmentTask
    assigned_tick: int
    status: AssignmentStatus = AssignmentStatus.ACTIVE
    ended_tick: int | None = None

    def __post_init__(self) -> None:
        if self.assigned_tick < 0:
            raise ValueError("Assignment tick must be nonnegative")
        if self.status == AssignmentStatus.ACTIVE and self.ended_tick is None:
            return
        if (
            self.status not in TERMINAL_ASSIGNMENT_STATUSES
            or self.ended_tick is None
            or self.ended_tick < self.assigned_tick
        ):
            raise ValueError("Invalid assignment status or end tick")

    def finish(self, status: AssignmentStatus, *, tick: int) -> "Assignment":
        if self.status != AssignmentStatus.ACTIVE or status not in TERMINAL_ASSIGNMENT_STATUSES:
            raise ValueError(f"Invalid assignment transition: {self.status} -> {status}")
        return replace(self, status=status, ended_tick=tick)
