
import hashlib
from datetime import datetime, timezone

import jwt
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Response,
    status,
)
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.admin_dependencies import get_current_admin
from app.core.dependencies import bearer_scheme
from app.core.security import (
    create_access_token,
    verify_password,
)
from app.db.session import get_db
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.admin_auth import (
    AdminLoginRequest,
    AdminLoginResponse,
    AdminResponse,
)


router = APIRouter(
    prefix="/admin/auth",
    tags=["Admin Authentication"],
)


def admin_payload(user: User) -> AdminResponse:
    return AdminResponse(
        id=user.id,
        name=user.full_name,
        role="platform_admin",
    )


@router.post(
    "/login",
    response_model=AdminLoginResponse,
)
def admin_login(
    payload: AdminLoginRequest,
    db: Session = Depends(get_db),
):
    repository = UserRepository(db)

    user = repository.get_by_email(
        str(payload.email).strip().lower()
    )

    if user is None or not verify_password(
        payload.password,
        user.password_hash,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="INVALID_CREDENTIALS",
        )

    if user.account_status != "ACTIVE":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ACCOUNT_INACTIVE",
        )

    if user.role != "PLATFORM_ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ADMIN_REQUIRED",
        )

    # Reuse the existing JWT implementation
    access_token = create_access_token(user.id)

    # Read expiry from the issued JWT
    decoded = jwt.decode(
        access_token,
        options={"verify_signature": False},
    )

    expires_at = datetime.fromtimestamp(
        decoded["exp"],
        tz=timezone.utc,
    )

    expires_in = max(
        0,
        int(
            (
                expires_at - datetime.now(timezone.utc)
            ).total_seconds()
        ),
    )

    token_hash = hashlib.sha256(
        access_token.encode("utf-8")
    ).hexdigest()

    # Save a revocable admin session
    db.execute(
        text("""
            INSERT INTO admin_sessions (
                user_id,
                token_hash,
                expires_at
            )
            VALUES (
                :user_id,
                :token_hash,
                :expires_at
            )
        """),
        {
            "user_id": user.id,
            "token_hash": token_hash,
            "expires_at": expires_at,
        },
    )

    db.commit()

    return AdminLoginResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
        admin=admin_payload(user),
    )


@router.get(
    "/me",
    response_model=AdminResponse,
)
def admin_me(
    current_admin: User = Depends(get_current_admin),
):
    return admin_payload(current_admin)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
)
def admin_logout(
    current_admin: User = Depends(get_current_admin),
    credentials: HTTPAuthorizationCredentials = Depends(
        bearer_scheme
    ),
    db: Session = Depends(get_db),
):
    token_hash = hashlib.sha256(
        credentials.credentials.encode("utf-8")
    ).hexdigest()

    db.execute(
        text("""
            UPDATE admin_sessions
            SET revoked_at = NOW()
            WHERE user_id = :user_id
              AND token_hash = :token_hash
              AND revoked_at IS NULL
        """),
        {
            "user_id": current_admin.id,
            "token_hash": token_hash,
        },
    )

    db.commit()

    return Response(status_code=204)
