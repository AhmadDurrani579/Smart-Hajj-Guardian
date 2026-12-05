
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.guidance_dependencies import require_paid_guidance
from app.db.session import get_db

from app.schemas.guidance import (
    JourneyType,
    GuidanceResponse,
    GuidanceStepResponse,
    GuidanceSourceResponse,
)

from app.services.guidance_service import GuidanceService


router = APIRouter(
    prefix="/guidance",
    tags=["Guidance"],
    dependencies=[Depends(get_current_user)],
)


# ----------------------------------------------------
# 1. Guidance catalogue (FREE)
# ----------------------------------------------------

@router.get(
    "",
    response_model=list[GuidanceResponse],
)
def get_all_guidance(
    journey_type: JourneyType | None = None,
    db: Session = Depends(get_db),
):
    """
    List available Hajj and Umrah guidance.
    Accessible to all authenticated users.
    """
    service = GuidanceService(db)
    return service.get_all_guidance(journey_type)


# ----------------------------------------------------
# 2. Guidance details (PAID)
# ----------------------------------------------------

@router.get(
    "/{guidance_id}",
    response_model=GuidanceResponse,
    dependencies=[Depends(require_paid_guidance)],
)
def get_guidance(
    guidance_id: int,
    db: Session = Depends(get_db),
):
    """
    Requires an active paid guidance entitlement.
    """
    service = GuidanceService(db)
    return service.get_guidance_by_id(guidance_id)


# ----------------------------------------------------
# 3. Guidance steps (PAID)
# ----------------------------------------------------

@router.get(
    "/{guidance_id}/steps",
    response_model=list[GuidanceStepResponse],
    dependencies=[Depends(require_paid_guidance)],
)
def get_guidance_steps(
    guidance_id: int,
    language: Literal["en", "ur"] = Query(
        default="en",
        description="Guidance language: en or ur",
    ),
    db: Session = Depends(get_db),
):
    """
    Requires payment.
    Supports English and Urdu.
    """
    service = GuidanceService(db)

    return service.get_localized_guidance_steps(
        guidance_id=guidance_id,
        language=language,
    )


# ----------------------------------------------------
# 4. Guidance religious sources (PAID)
# ----------------------------------------------------

@router.get(
    "/{guidance_id}/steps/{step_id}/sources",
    response_model=list[GuidanceSourceResponse],
    dependencies=[Depends(require_paid_guidance)],
)
def get_guidance_step_sources(
    guidance_id: int,
    step_id: int,
    db: Session = Depends(get_db),
):
    """
    Requires payment to access religious references.
    """
    service = GuidanceService(db)
    return service.get_step_sources(guidance_id, step_id)
