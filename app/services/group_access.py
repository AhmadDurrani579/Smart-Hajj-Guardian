
from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session


def require_active_group(
    db: Session,
    group_id: int,
) -> None:
    """
    Ensure the group is active.

    The shared row lock prevents the admin from
    changing group status until the current
    database transaction finishes.
    """

    is_active = db.execute(
        text("""
            SELECT is_active
            FROM chat_groups
            WHERE id = :group_id
            FOR SHARE
        """),
        {"group_id": group_id},
    ).scalar_one_or_none()

    if is_active is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="GROUP_NOT_FOUND",
        )

    if not is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="GROUP_INACTIVE",
        )
