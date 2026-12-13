
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.models.user import User


router = APIRouter(
    prefix="/guidance-access",
    tags=["Guidance Access"],
)


@router.get("/me")
def get_my_guidance_access(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()

    is_paid = db.execute(
        text("""
            SELECT EXISTS (
                SELECT 1
                FROM guidance_entitlements
                WHERE user_id = :user_id
                  AND product_id = :product_id
                  AND is_active = TRUE
            )
        """),
        {
            "user_id": current_user.id,
            "product_id": settings.GUIDANCE_PRODUCT_ID,
        },
    ).scalar()

    return {
        "user_id": current_user.id,
        "is_paid": bool(is_paid),
        "guidance_unlocked": bool(is_paid),
    }
