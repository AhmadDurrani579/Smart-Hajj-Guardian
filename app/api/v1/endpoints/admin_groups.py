
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.admin_dependencies import get_current_admin
from app.db.session import get_db
from app.models.user import User

from app.schemas.admin_groups import (
    AdminGroupDetail,
    AdminGroupListResponse,
    AdminGroupStatusRequest,
    AdminGroupStatusResponse,
)

router = APIRouter(
    prefix="/admin/groups",
    tags=["Admin - Group Management"],
    dependencies=[Depends(get_current_admin)],
)


# ==========================================
# GET ALL GROUPS
# ==========================================

@router.get("", response_model=AdminGroupListResponse)
def list_admin_groups(
    search: str | None = Query(None, max_length=150),
    status: Literal["all", "active", "inactive"] = "all",
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    params = {
        "search": f"%{search.strip()}%" if search else None,
        "status": status,
        "limit": page_size,
        "offset": (page - 1) * page_size,
    }

    where_sql = """
        WHERE (CAST(:search AS TEXT) IS NULL
               OR cg.group_name ILIKE CAST(:search AS TEXT))
          AND (
               :status = 'all'
               OR (:status = 'active' AND cg.is_active = TRUE)
               OR (:status = 'inactive' AND cg.is_active = FALSE)
          )
    """

    total = db.execute(
        text(f"""
            SELECT COUNT(*)
            FROM chat_groups cg
            {where_sql}
        """),
        params,
    ).scalar_one()

    rows = db.execute(
        text(f"""
            SELECT
                cg.id,
                cg.group_name AS name,
                cg.is_active,
                cg.created_at,
                u.id AS leader_id,
                u.full_name AS leader_name,
                COUNT(gm.id) AS member_count
            FROM chat_groups cg
            JOIN users u
              ON u.id = cg.leader_id
            LEFT JOIN group_members gm
              ON gm.group_id = cg.id
             AND gm.is_active = TRUE
            {where_sql}
            GROUP BY
                cg.id,
                cg.group_name,
                cg.is_active,
                cg.created_at,
                u.id,
                u.full_name
            ORDER BY cg.created_at DESC, cg.id DESC
            LIMIT :limit OFFSET :offset
        """),
        params,
    ).mappings().all()

    return {
        "items": [
            {
                "id": row["id"],
                "name": row["name"],
                "leader": {
                    "id": row["leader_id"],
                    "name": row["leader_name"],
                },
                "member_count": row["member_count"],
                "is_active": row["is_active"],
                "created_at": row["created_at"],
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


# ==========================================
# GET GROUP DETAILS
# ==========================================

@router.get(
    "/{group_id}",
    response_model=AdminGroupDetail,
)
def get_admin_group(
    group_id: int,
    db: Session = Depends(get_db),
):
    group = db.execute(
        text("""
            SELECT
                cg.id,
                cg.group_name AS name,
                cg.is_active,
                cg.created_at,
                u.id AS leader_id,
                u.full_name AS leader_name
            FROM chat_groups cg
            JOIN users u ON u.id = cg.leader_id
            WHERE cg.id = :group_id
        """),
        {"group_id": group_id},
    ).mappings().first()

    if group is None:
        raise HTTPException(
            status_code=404,
            detail="GROUP_NOT_FOUND",
        )

    members = db.execute(
        text("""
            SELECT
                u.id,
                u.full_name AS name,
                gm.role
            FROM group_members gm
            JOIN users u ON u.id = gm.user_id
            WHERE gm.group_id = :group_id
              AND gm.is_active = TRUE
            ORDER BY u.id
        """),
        {"group_id": group_id},
    ).mappings().all()

    return {
        "id": group["id"],
        "name": group["name"],
        "is_active": group["is_active"],
        "created_at": group["created_at"],
        "leader": {
            "id": group["leader_id"],
            "name": group["leader_name"],
        },
        "member_count": len(members),
        "members": [dict(member) for member in members],
    }


# ==========================================
# ACTIVATE / DEACTIVATE GROUP
# ==========================================

@router.patch(
    "/{group_id}/status",
    response_model=AdminGroupStatusResponse,
)
def change_group_status(
    group_id: int,
    payload: AdminGroupStatusRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(get_current_admin),
):
    try:
        group = db.execute(
            text("""
                SELECT id, is_active
                FROM chat_groups
                WHERE id = :group_id
                FOR UPDATE
            """),
            {"group_id": group_id},
        ).mappings().first()

        if group is None:
            raise HTTPException(
                status_code=404,
                detail="GROUP_NOT_FOUND",
            )

        old_is_active = group["is_active"]

        # Repeated requests are idempotent.
        if old_is_active == payload.is_active:
            db.rollback()
            return {
                "id": group_id,
                "is_active": old_is_active,
            }

        db.execute(
            text("""
                UPDATE chat_groups
                SET is_active = :is_active
                WHERE id = :group_id
            """),
            {
                "group_id": group_id,
                "is_active": payload.is_active,
            },
        )

        action = (
            "group.reactivated"
            if payload.is_active
            else "group.deactivated"
        )

        db.execute(
            text("""
                INSERT INTO admin_audit_logs (
                    actor_user_id,
                    target_group_id,
                    category,
                    action,
                    old_is_active,
                    new_is_active,
                    reason
                )
                VALUES (
                    :actor_id,
                    :group_id,
                    'groups',
                    :action,
                    :old_status,
                    :new_status,
                    :reason
                )
            """),
            {
                "actor_id": admin.id,
                "group_id": group_id,
                "action": action,
                "old_status": old_is_active,
                "new_status": payload.is_active,
                "reason": payload.reason,
            },
        )

        db.commit()

        return {
            "id": group_id,
            "is_active": payload.is_active,
        }

    except Exception:
        db.rollback()
        raise
