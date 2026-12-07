"""Response models that belong to the HTTP API rather than the shared simulation contracts."""

from typing import Literal

from drsim.shared.schemas import ContractModel


class HealthResponse(ContractModel):
    status: Literal["ok"]
