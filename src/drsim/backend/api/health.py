"""Liveness endpoint."""

from fastapi import APIRouter

from drsim.backend.api.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness check",
    description=(
        "Confirms that the API process is running and can answer requests. "
        "It does not check whether the simulation or any other service is ready."
    ),
)
async def get_health() -> HealthResponse:
    return HealthResponse(status="ok")
