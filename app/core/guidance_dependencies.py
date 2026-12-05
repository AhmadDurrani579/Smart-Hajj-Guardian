
from fastapi import Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.config import get_settings
from app.db.session import get_db
from app.models.user import User


def require_paid_guidance(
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

    if not is_paid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "GUIDANCE_PURCHASE_REQUIRED",
                "message": (
                    "Please complete the AED 100 payment "
                    "to access Hajj and Umrah guidance."
                ),
                "amount": settings.GUIDANCE_PRICE,
                "currency": settings.GUIDANCE_CURRENCY,
                "is_paid": False,
            },
        )

    return current_user
