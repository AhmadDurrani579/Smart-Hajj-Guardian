
import time
import secrets
from decimal import Decimal

import requests

from app.core.config import get_settings


class VaultsPayService:

    def __init__(self):
        settings = get_settings()

        self.BASE_URL = settings.VAULTSPAY_BASE_URL.rstrip("/")
        self.client_id = settings.VAULTSPAY_CLIENT_ID
        self.client_secret = settings.VAULTSPAY_CLIENT_SECRET
        
        self.access_token = None
        self.token_expiry_time = 0
        self.callback_url = settings.VAULTSPAY_CALLBACK_URL


    def _post(
        self,
        endpoint: str,
        payload: dict,
        authenticated: bool = True,
    ) -> dict:

        headers = {}

        if authenticated:
            headers["accessToken"] = self.get_token()

        response = requests.post(
            f"{self.BASE_URL}/{endpoint}",
            json=payload,
            headers=headers,
            timeout=15,
        )

        response.raise_for_status()

        result = response.json()

        api_code = result.get("code")
        api_message = str(
            result.get("message", "")
        ).strip().upper()

        # VaultsPay sandbox sometimes omits the API code.
        # Accept the observed success-message format only
        # for supported endpoints.
        allowed_endpoints = {
            "merchant-auth",
            "get-vaultspay-allowed-payment-methods",
            "initialize-merchant-payment",
            "get-transaction-details",
        }

        if api_code is not None:
            request_success = str(api_code) == "200"
        else:
            request_success = (
                endpoint in allowed_endpoints
                and api_message in {
                    "SUCCESS",
                    "SUCCESSFUL",
                    "SUCCESSFUL.",
                }
                and result.get("data") is not None
            )

        if not request_success:
            raise RuntimeError(
                f"VaultsPay {endpoint} failed: "
                f"HTTP={response.status_code}, "
                f"API code={api_code}, "
                f"message={api_message or 'Unknown error'}"
            )

        return result

    def get_token(self) -> str:

        if (
            self.access_token
            and time.time() < self.token_expiry_time
        ):
            return self.access_token

        if not self.client_id or not self.client_secret:
            raise RuntimeError(
                "VaultsPay credentials are not configured"
            )

        result = self._post(
            endpoint="merchant-auth",
            payload={
                "clientId": self.client_id,
                "clientSecret": self.client_secret,
            },
            authenticated=False,
        )

        data = result["data"]

        token = data["access_token"]
        expiry = int(data["token_expiry"])

        self.access_token = token
        self.token_expiry_time = (
            time.time() + max(0, expiry - 30)
        )

        return token


    def get_payment_methods(self, currency: str = "AED") -> dict:

        result = self._post(
            endpoint="get-vaultspay-allowed-payment-methods",
            payload={
                "currencyCode": currency.lower(),
                "channelName": "web",
            },
        )

        for item in result.get("data", []):
            name = str(item.get("name", "")).upper()

            if "VISA" in name or "MASTER" in name:
                return {
                    "status": "success",
                    "method_code": item["code"],
                }

        raise RuntimeError(
            f"Visa/Mastercard payment method unavailable for {currency}"
        )

    def initiate_payment(
        self,
        amount: Decimal,
        client_reference: str | None = None,
        currency: str = "AED",
    ) -> dict:

        if not amount.is_finite() or amount <= 0:
            raise ValueError(
                "Payment amount must be positive"
            )

        method = self.get_payment_methods(currency=currency)

        reference = (
            client_reference
            or f"GUIDANCE_{secrets.token_hex(12)}"
        )
        
        result = self._post(
            endpoint="initialize-merchant-payment",
            payload={
                "amount": str(amount),
                "expiryInSeconds": "7200",
                "schemaCode": method["method_code"],
                "channelName": "web",
                "clientReference": reference,
                "callBackUrl": self.callback_url,  # NEW
            },
        )

        data = result["data"]

        return {
            "status": "success",
            "payment_url": data["paymentUrl"],
            "payment_id": data["paymentId"],
            "client_reference": reference,
        }

    def verify_payment(
        self,
        payment_id: str,
    ) -> dict:

        result = self._post(
            endpoint="get-transaction-details",
            payload={
                "transactionId": payment_id,
                "accessToken": self.get_token(),
            },
        )

        data = result["data"]

        return {
            "status": data["transactionStatus"],
            "transaction_id": data["transactionId"],
            "currency": data["currency"],
            "amount": data.get("transactionAmount"),
            "subtotal": data.get("transactionSubTotalAmount"),
            "fee": data.get("transactionFee"),
            "vat": data.get("transactionVat"),
            "client_reference": data.get("clientReference"),
        }
