"""Process liveness endpoint."""

from fastapi import APIRouter

router = APIRouter(tags=["platform"])


@router.get("/health", summary="Check API liveness")
def health() -> dict[str, str]:
    """Report that the API process is responding; no storage check is performed."""
    return {"status": "ok"}
