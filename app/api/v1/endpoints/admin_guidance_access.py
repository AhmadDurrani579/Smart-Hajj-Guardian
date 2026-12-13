
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.admin_dependencies import get_current_admin
from app.core.config import get_settings
from app.db.session import get_db
from app.models.user import User


router = APIRouter(
    prefix="/admin/users",
    tags=["Admin - Guidance Access"],
)


class GuidanceAccessUpdate(BaseModel):
    is_paid: bool
    reason: str = Field(min_length=3, max_length=500)


@router.get("/{user_id}/guidance-access")
def get_user_guidance_access(
    user_id: int,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    settings = get_settings()

    user = db.execute(
        text("""
            SELECT id, full_name
            FROM users
            WHERE id = :user_id
        """),
        {"user_id": user_id},
    ).mappings().first()

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="USER_NOT_FOUND",
        )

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
            "user_id": user_id,
            "product_id": settings.GUIDANCE_PRODUCT_ID,
        },
    ).scalar()

    return {
        "user_id": user_id,
        "full_name": user["full_name"],
        "is_paid": bool(is_paid),
        "guidance_unlocked": bool(is_paid),
    }


@router.patch("/{user_id}/guidance-access")
def update_user_guidance_access(
    user_id: int,
    payload: GuidanceAccessUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    settings = get_settings()

    reason = payload.reason.strip()

    if len(reason) < 3:
        raise HTTPException(
            status_code=422,
            detail="APPROVAL_REASON_REQUIRED",
        )

    try:
        # Lock the user row to serialize approval
        # changes for this user.
        user = db.execute(
            text("""
                SELECT id, role
                FROM users
                WHERE id = :user_id
                FOR UPDATE
            """),
            {"user_id": user_id},
        ).mappings().first()

        if user is None:
            raise HTTPException(
                status_code=404,
                detail="USER_NOT_FOUND",
            )

        if user["role"] != "PILGRIM":
            raise HTTPException(
                status_code=403,
                detail="ONLY_PILGRIM_ACCESS_CAN_BE_UPDATED",
            )

        existing = db.execute(
            text("""
                SELECT product_id, is_active
                FROM guidance_entitlements
                WHERE user_id = :user_id
                FOR UPDATE
            """),
            {"user_id": user_id},
        ).mappings().first()

        if (
            existing is not None
            and existing["product_id"]
            != settings.GUIDANCE_PRODUCT_ID
        ):
            raise HTTPException(
                status_code=409,
                detail="ENTITLEMENT_PRODUCT_CONFLICT",
            )

        old_is_paid = (
            bool(existing["is_active"])
            if existing is not None
            else False
        )

        new_is_paid = payload.is_paid

        if existing is None:
            db.execute(
                text("""
                    INSERT INTO guidance_entitlements (
                        user_id,
                        product_id,
                        is_active
                    )
                    VALUES (
                        :user_id,
                        :product_id,
                        :is_paid
                    )
                """),
                {
                    "user_id": user_id,
                    "product_id": settings.GUIDANCE_PRODUCT_ID,
                    "is_paid": new_is_paid,
                },
            )
        else:
            db.execute(
                text("""
                    UPDATE guidance_entitlements
                    SET is_active = :is_paid
                    WHERE user_id = :user_id
                      AND product_id = :product_id
                """),
                {
                    "is_paid": new_is_paid,
                    "user_id": user_id,
                    "product_id": settings.GUIDANCE_PRODUCT_ID,
                },
            )

        # Record a history entry only when status changes.
        if old_is_paid != new_is_paid:
            db.execute(
                text("""
                    INSERT INTO guidance_access_audit (
                        user_id,
                        admin_user_id,
                        old_is_paid,
                        new_is_paid,
                        reason
                    )
                    VALUES (
                        :user_id,
                        :admin_user_id,
                        :old_is_paid,
                        :new_is_paid,
                        :reason
                    )
                """),
                {
                    "user_id": user_id,
                    "admin_user_id": admin.id,
                    "old_is_paid": old_is_paid,
                    "new_is_paid": new_is_paid,
                    "reason": reason,
                },
            )

        db.commit()

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="GUIDANCE_ACCESS_UPDATE_FAILED",
        )

    return {
        "user_id": user_id,
        "product_id": settings.GUIDANCE_PRODUCT_ID,
        "is_paid": new_is_paid,
        "guidance_unlocked": new_is_paid,
        "updated_by": admin.id,
    }
