
import logging
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.services.vaults_pay import VaultsPayService
from decimal import Decimal
from app.core.config import get_settings
from pydantic import BaseModel, Field
from fastapi import Request
from app.services.guidance_payment_service import (
    verify_and_unlock_guidance,
)
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/payments",
    tags=["Guidance Payments"],
)

vault_service = VaultsPayService()

# Sandbox testing only.
settings = get_settings()

GUIDANCE_PRODUCT_ID = settings.GUIDANCE_PRODUCT_ID
GUIDANCE_PRICE = Decimal(settings.GUIDANCE_PRICE)
GUIDANCE_CURRENCY = settings.GUIDANCE_CURRENCY.upper()

@router.post("/initiate")
def initiate_guidance_payment(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Generate a unique reference for this purchase.
    reference = f"SHG-{uuid.uuid4().hex}"

    try:
        # Create payment with VaultsPay sandbox.
        result = vault_service.initiate_payment(
            amount=GUIDANCE_PRICE,
            client_reference=reference,
            currency=GUIDANCE_CURRENCY,
        )

        payment_id = result["payment_id"]
        logger.info(
            "VaultsPay callback received for payment_id=%s",
            payment_id,
        )
        payment_url = result["payment_url"]

    except Exception:
        logger.exception("VaultsPay initialization failed")
        raise HTTPException(
            status_code=502,
            detail="PAYMENT_INITIALIZATION_FAILED",
        )

    try:
        # Save pending payment against authenticated user.
        db.execute(
            text("""
                INSERT INTO guidance_payments (
                    user_id,
                    payment_id,
                    client_reference,
                    product_id,
                    amount,
                    currency,
                    status
                )
                VALUES (
                    :user_id,
                    :payment_id,
                    :reference,
                    :product_id,
                    :amount,
                    :currency,
                    'PENDING'
                )
            """),
            {
                "user_id": current_user.id,
                "payment_id": payment_id,
                "reference": reference,
                "product_id": GUIDANCE_PRODUCT_ID,
                "amount": GUIDANCE_PRICE,
                "currency": GUIDANCE_CURRENCY,
            },
        )

        db.commit()

    except Exception:
        db.rollback()
        logger.exception("Failed to save pending payment")
        raise HTTPException(
            status_code=500,
            detail="PAYMENT_RECORD_FAILED",
        )

    return {
        "status": "pending",
        "payment_id": payment_id,
        "payment_url": payment_url,
        "amount": str(GUIDANCE_PRICE),
        "currency": GUIDANCE_CURRENCY,
        "product_id": GUIDANCE_PRODUCT_ID,
    }


class VerifyPaymentRequest(BaseModel):
    payment_id: str = Field(min_length=1)


@router.post("/verify")
def verify_guidance_payment(
    request: VerifyPaymentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # 1. Find the payment belonging to the authenticated user.
    payment = db.execute(
        text("""
            SELECT id, user_id, payment_id,
                   product_id, amount, currency, status
            FROM guidance_payments
            WHERE payment_id = :payment_id
              AND user_id = :user_id
        """),
        {
            "payment_id": request.payment_id,
            "user_id": current_user.id,
        },
    ).mappings().first()

    if payment is None:
        raise HTTPException(
            status_code=404,
            detail="PAYMENT_NOT_FOUND_FOR_USER",
        )

    # 2. Independently verify with VaultsPay.
    try:
        verified = vault_service.verify_payment(
            request.payment_id
        )
    except Exception:
        logger.exception("VaultsPay verification failed")
        raise HTTPException(
            status_code=502,
            detail="PAYMENT_VERIFICATION_FAILED",
        )

    # 3. Check payment status and identity.
    if (
        str(verified.get("status", "")).upper() != "SUCCESS"
        or verified.get("transaction_id") != payment["payment_id"]
    ):
        raise HTTPException(
            status_code=409,
            detail="PAYMENT_NOT_CONFIRMED",
        )

    # 4. Validate total amount and currency.
    try:
        actual_amount = Decimal(str(verified["amount"]))
        expected_amount = Decimal(str(payment["amount"]))
        currency = str(verified["currency"]).upper()
    except (TypeError, ValueError, KeyError):
        raise HTTPException(
            status_code=409,
            detail="PAYMENT_DETAILS_INVALID",
        )

    if (
        not actual_amount.is_finite()
        or actual_amount != expected_amount
        or actual_amount != GUIDANCE_PRICE
        or currency != payment["currency"].upper()
        or currency != GUIDANCE_CURRENCY
        or payment["product_id"] != GUIDANCE_PRODUCT_ID
    ):
        raise HTTPException(
            status_code=409,
            detail="PAYMENT_DETAILS_MISMATCH",
        )

    # 5. Update Neon in a single database transaction.
    try:
        locked_payment = db.execute(
            text("""
                SELECT id, user_id, status
                FROM guidance_payments
                WHERE id = :payment_row_id
                FOR UPDATE
            """),
            {"payment_row_id": payment["id"]},
        ).mappings().first()

        if (
            locked_payment is None
            or locked_payment["user_id"] != current_user.id
        ):
            raise HTTPException(
                status_code=409,
                detail="PAYMENT_OWNERSHIP_MISMATCH",
            )

        if locked_payment["status"] == "FAILED":
            raise HTTPException(
                status_code=409,
                detail="PAYMENT_NOT_ELIGIBLE",
            )

        # A previously successful payment should already have
        # an entitlement. Do not recreate revoked entitlements.
        if locked_payment["status"] == "SUCCESS":
            active = db.execute(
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
                    "product_id": GUIDANCE_PRODUCT_ID,
                },
            ).scalar()

            db.commit()

            if not active:
                raise HTTPException(
                    status_code=409,
                    detail="ENTITLEMENT_NOT_ACTIVE",
                )

            return {
                "status": "SUCCESS",
                "is_paid": True,
                "guidance_unlocked": True,
                "payment_id": request.payment_id,
            }

        # Do not reactivate an existing revoked entitlement.
        existing_entitlement = db.execute(
            text("""
                SELECT is_active
                FROM guidance_entitlements
                WHERE user_id = :user_id
                FOR UPDATE
            """),
            {"user_id": current_user.id},
        ).scalar_one_or_none()

        if existing_entitlement is False:
            raise HTTPException(
                status_code=409,
                detail="ENTITLEMENT_REVOKED",
            )

        db.execute(
            text("""
                UPDATE guidance_payments
                SET status = 'SUCCESS',
                    verified_at = NOW()
                WHERE id = :payment_row_id
                  AND status = 'PENDING'
            """),
            {"payment_row_id": payment["id"]},
        )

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
                    TRUE
                )
                ON CONFLICT (user_id) DO NOTHING
            """),
            {
                "user_id": current_user.id,
                "product_id": GUIDANCE_PRODUCT_ID,
            },
        )

        db.commit()

    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Payment database update failed")
        raise HTTPException(
            status_code=500,
            detail="PAYMENT_DATABASE_UPDATE_FAILED",
        )

    return {
        "status": "SUCCESS",
        "is_paid": True,
        "guidance_unlocked": True,
        "payment_id": request.payment_id,
        "product_id": GUIDANCE_PRODUCT_ID,
    }

@router.post("/callback")
async def payment_callback(
    request: Request,
    db: Session = Depends(get_db),
):
    content_type = request.headers.get(
        "content-type", ""
    )

    if "application/json" in content_type:
        payload = await request.json()
    else:
        payload = dict(await request.form())

    payment_id = payload.get("vpTransactionId")

    if not isinstance(payment_id, str) or not payment_id:
        raise HTTPException(
            status_code=400,
            detail="MISSING_TRANSACTION_ID",
        )

    return await run_in_threadpool(
        verify_and_unlock_guidance,
        db,
        payment_id,
    )