
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.core.admin_dependencies import get_current_admin
from app.core.config import get_settings
from app.db.session import get_db
from app.models.user import User

from app.schemas.admin_users import (
    AdminUserListItem,
    AdminUserListResponse,
    AdminUserStatusRequest,
    AdminUserStatusResponse,
)


router = APIRouter(
    prefix="/admin/users",
    tags=["Admin - User Management"],
    dependencies=[Depends(get_current_admin)],
)


# ----------------------------------------------------
# 1. List users with payment status
# ----------------------------------------------------

@router.get(
    "",
    response_model=AdminUserListResponse,
)
def list_users(
    search: str | None = Query(default=None, max_length=150),
    status: Literal["all", "active", "inactive"] = "all",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    filters = []

    if search and search.strip():
        term = f"%{search.strip()}%"

        filters.append(
            or_(
                User.full_name.ilike(term),
                User.email.ilike(term),
            )
        )

    if status == "active":
        filters.append(User.account_status == "ACTIVE")

    elif status == "inactive":
        filters.append(User.account_status != "ACTIVE")

    total = db.scalar(
        select(func.count(User.id)).where(*filters)
    ) or 0

    users = db.scalars(
        select(User)
        .where(*filters)
        .order_by(
            User.created_at.desc(),
            User.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    # Fetch payment status for all users on this page
    # in one database query.
    user_ids = [user.id for user in users]

    paid_user_ids = set()

    if user_ids:
        settings = get_settings()

        rows = db.execute(
            text("""
                SELECT user_id
                FROM guidance_entitlements
                WHERE user_id = ANY(:user_ids)
                  AND product_id = :product_id
                  AND is_active = TRUE
            """),
            {
                "user_ids": user_ids,
                "product_id": settings.GUIDANCE_PRODUCT_ID,
            },
        ).scalars().all()

        paid_user_ids = set(rows)

    items = [
        AdminUserListItem(
            id=user.id,
            name=user.full_name,
            email=user.email,
            is_active=user.account_status == "ACTIVE",
            is_paid=user.id in paid_user_ids,
            registered_at=user.created_at,
        )
        for user in users
    ]

    return AdminUserListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


# ----------------------------------------------------
# 2. Change account status (existing functionality)
# ----------------------------------------------------

@router.patch(
    "/{user_id}/status",
    response_model=AdminUserStatusResponse,
)
def change_user_status(
    user_id: int,
    payload: AdminUserStatusRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        user = db.execute(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
        ).scalar_one_or_none()

        if user is None:
            raise HTTPException(
                status_code=404,
                detail="USER_NOT_FOUND",
            )

        if user.id == admin.id and not payload.is_active:
            raise HTTPException(
                status_code=409,
                detail="SELF_DEACTIVATION",
            )

        old_is_active = user.account_status == "ACTIVE"

        if old_is_active == payload.is_active:
            return AdminUserStatusResponse(
                id=user.id,
                is_active=old_is_active,
            )

        user.account_status = (
            "ACTIVE" if payload.is_active else "INACTIVE"
        )

        action = (
            "user.reactivated"
            if payload.is_active
            else "user.deactivated"
        )

        db.execute(
            text("""
                INSERT INTO admin_audit_logs (
                    actor_user_id,
                    target_user_id,
                    category,
                    action,
                    old_is_active,
                    new_is_active,
                    reason
                )
                VALUES (
                    :actor_id,
                    :target_id,
                    'users',
                    :action,
                    :old_status,
                    :new_status,
                    :reason
                )
            """),
            {
                "actor_id": admin.id,
                "target_id": user.id,
                "action": action,
                "old_status": old_is_active,
                "new_status": payload.is_active,
                "reason": payload.reason,
            },
        )

        db.commit()

        return AdminUserStatusResponse(
            id=user.id,
            is_active=payload.is_active,
        )

    except Exception:
        db.rollback()
        raise


# ----------------------------------------------------
# 3. User details with payment status
# ----------------------------------------------------

@router.get("/{user_id}")
def get_admin_user_details(
    user_id: int,
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="USER_NOT_FOUND",
        )

    group = db.execute(
        text("""
            SELECT
                cg.id,
                cg.group_name AS name,
                gm.role
            FROM group_members gm
            JOIN chat_groups cg
                ON cg.id = gm.group_id
            WHERE gm.user_id = :user_id
              AND gm.is_active = TRUE
            ORDER BY gm.id DESC
            LIMIT 1
        """),
        {"user_id": user_id},
    ).mappings().first()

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
            "user_id": user_id,
            "product_id": settings.GUIDANCE_PRODUCT_ID,
        },
    ).scalar()

    return {
        "id": user.id,
        "name": user.full_name,
        "email": user.email,
        "is_active": user.account_status == "ACTIVE",
        "is_paid": bool(is_paid),
        "registered_at": user.created_at,
        "current_group": dict(group) if group else None,
    }
