
import hashlib

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.dependencies import (
    bearer_scheme,
    get_current_user,
)
from app.db.session import get_db
from app.models.user import User


def get_current_admin(
    current_user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(
        bearer_scheme
    ),
    db: Session = Depends(get_db),
) -> User:
    if current_user.role != "PLATFORM_ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ADMIN_REQUIRED",
        )

    token_hash = hashlib.sha256(
        credentials.credentials.encode("utf-8")
    ).hexdigest()

    session_valid = db.execute(
        text("""
            SELECT EXISTS (
                SELECT 1
                FROM admin_sessions
                WHERE user_id = :user_id
                  AND token_hash = :token_hash
                  AND revoked_at IS NULL
                  AND expires_at > NOW()
            )
        """),
        {
            "user_id": current_user.id,
            "token_hash": token_hash,
        },
    ).scalar_one()

    if not session_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="SESSION_EXPIRED",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return current_user
