
import logging
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services.vaults_pay import VaultsPayService


logger = logging.getLogger(__name__)


def verify_and_unlock_guidance(
    db: Session,
    payment_id: str,
) -> dict:

    settings = get_settings()

    # STEP 1: Find the payment stored in Neon.
    payment = db.execute(
        text("""
            SELECT
                id,
                user_id,
                payment_id,
                product_id,
                amount,
                currency,
                status
            FROM guidance_payments
            WHERE payment_id = :payment_id
        """),
        {"payment_id": payment_id},
    ).mappings().first()

    if payment is None:
        raise HTTPException(
            status_code=404,
            detail="PAYMENT_NOT_FOUND",
        )

    # STEP 2: Verify independently with VaultsPay.
    try:
        vault_service = VaultsPayService()

        verified = vault_service.verify_payment(
            payment_id
        )

    except Exception:
        logger.exception(
            "VaultsPay verification failed for %s",
            payment_id,
        )
        raise HTTPException(
            status_code=502,
            detail="PAYMENT_VERIFICATION_FAILED",
        )

    # STEP 3: Confirm successful transaction.
    if (
        str(verified.get("status", "")).upper()
        != "SUCCESS"
    ):
        raise HTTPException(
            status_code=409,
            detail="PAYMENT_NOT_SUCCESSFUL",
        )

    if verified.get("transaction_id") != payment_id:
        raise HTTPException(
            status_code=409,
            detail="PAYMENT_ID_MISMATCH",
        )

    # STEP 4: Validate total charge and currency.
    try:
        actual_amount = Decimal(
            str(verified["amount"])
        )
        expected_amount = Decimal(
            str(payment["amount"])
        )
    except (KeyError, TypeError, InvalidOperation):
        raise HTTPException(
            status_code=409,
            detail="INVALID_PAYMENT_AMOUNT",
        )

    actual_currency = str(
        verified.get("currency", "")
    ).upper()

    if (
        not actual_amount.is_finite()
        or actual_amount != expected_amount
        or actual_currency != str(payment["currency"]).upper()
        or payment["product_id"]
        != settings.GUIDANCE_PRODUCT_ID
    ):
        raise HTTPException(
            status_code=409,
            detail="PAYMENT_DETAILS_MISMATCH",
        )

    # STEP 5: Update payment and entitlement atomically.
    try:
        locked_payment = db.execute(
            text("""
                SELECT id, user_id, status
                FROM guidance_payments
                WHERE id = :id
                FOR UPDATE
            """),
            {"id": payment["id"]},
        ).mappings().first()

        if (
            locked_payment is None
            or locked_payment["user_id"] != payment["user_id"]
        ):
            raise HTTPException(
                status_code=409,
                detail="PAYMENT_RECORD_CHANGED",
            )

        if locked_payment["status"] == "FAILED":
            raise HTTPException(
                status_code=409,
                detail="PAYMENT_NOT_ELIGIBLE",
            )

        entitlement = db.execute(
            text("""
                SELECT product_id, is_active
                FROM guidance_entitlements
                WHERE user_id = :user_id
                FOR UPDATE
            """),
            {"user_id": payment["user_id"]},
        ).mappings().first()

        # Do not restore an entitlement that was
        # deliberately revoked.
        if entitlement and not entitlement["is_active"]:
            raise HTTPException(
                status_code=409,
                detail="ENTITLEMENT_REVOKED",
            )

        # Idempotent handling of repeated callbacks.
        if locked_payment["status"] == "SUCCESS":
            if (
                not entitlement
                or entitlement["product_id"]
                != settings.GUIDANCE_PRODUCT_ID
            ):
                raise HTTPException(
                    status_code=409,
                    detail="ENTITLEMENT_INCONSISTENT",
                )

            db.commit()

            return {
                "status": "SUCCESS",
                "guidance_unlocked": True,
            }

        db.execute(
            text("""
                UPDATE guidance_payments
                SET
                    status = 'SUCCESS',
                    verified_at = NOW()
                WHERE id = :id
                  AND status = 'PENDING'
            """),
            {"id": payment["id"]},
        )

        if entitlement is None:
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
                """),
                {
                    "user_id": payment["user_id"],
                    "product_id": settings.GUIDANCE_PRODUCT_ID,
                },
            )

        db.commit()

        return {
            "status": "SUCCESS",
            "guidance_unlocked": True,
        }

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        logger.exception(
            "Failed to unlock guidance for payment %s",
            payment_id,
        )

        raise HTTPException(
            status_code=500,
            detail="PAYMENT_DATABASE_UPDATE_FAILED",
        )
