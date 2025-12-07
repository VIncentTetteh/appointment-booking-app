import hmac, hashlib, httpx, uuid
from typing import Optional, Dict, Any
from app.core.config import settings
import logging
logger = logging.getLogger(__name__)

class PaystackClient:
    def __init__(self, secret: Optional[str] = None, base_url: Optional[str] = None):
        self.secret = secret or settings.PAYSTACK_SECRET
        self.base = base_url or settings.PAYSTACK_BASE
        if not self.secret:
            raise RuntimeError("PAYSTACK_SECRET not configured")
        self._headers = {"Authorization": f"Bearer {self.secret}", "Content-Type": "application/json"}

    async def initialize_transaction(self, email: str, amount_gh: float, reference: Optional[str] = None, callback_url: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None, split_code: Optional[str] = None, subaccount: Optional[str] = None, plan: Optional[str] = None):
        payload = {"email": email, "amount": int(round(amount_gh * 100))}
        if reference: payload["reference"] = reference
        if callback_url: payload["callback_url"] = callback_url
        if metadata: payload["metadata"] = metadata
        if split_code: payload["split_code"] = split_code
        if subaccount: payload["subaccount"] = subaccount
        if plan: payload["plan"] = plan
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(f"{self.base}/transaction/initialize", json=payload, headers=self._headers)
            resp.raise_for_status()
            return resp.json()

    async def verify_transaction(self, reference: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(f"{self.base}/transaction/verify/{reference}", headers=self._headers)
            resp.raise_for_status()
            return resp.json()

    async def create_subscription(self, customer: Dict[str, Any], plan: str):
        payload = {"plan": plan}
        if "customer_code" in customer: payload["customer"] = customer["customer_code"]
        elif "id" in customer: payload["customer"] = customer["id"]
        else: payload["customer"] = customer.get("email")
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(f"{self.base}/subscription", json=payload, headers=self._headers)
            resp.raise_for_status()
            return resp.json()

    async def create_transfer_recipient(self, type: str, name: str = None, account_number: str = None, bank_code: str = None, currency: str = "NGN", description: str = None, metadata: dict | None = None):
        payload = {"type": type, "currency": currency}
        if name: payload["name"] = name
        if account_number: payload["account_number"] = account_number
        if bank_code: payload["bank_code"] = bank_code
        if description: payload["description"] = description
        if metadata: payload["metadata"] = metadata
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(f"{self.base}/transferrecipient", json=payload, headers=self._headers)
            resp.raise_for_status()
            return resp.json()

    async def initiate_transfer(self, source: str, reason: str, amount_gh: float, recipient: str, reference: str | None = None, currency: str = "NGN", metadata: dict | None = None):
        ref = reference or f"payout_{uuid.uuid4().hex[:12]}"
        payload = {"source": source, "amount": int(round(amount_gh * 100)), "recipient": recipient, "currency": currency, "reason": reason, "reference": ref}
        if metadata: payload["metadata"] = metadata
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(f"{self.base}/transfer", json=payload, headers=self._headers)
            resp.raise_for_status()
            return resp.json()

    def verify_webhook_signature(self, body: bytes, signature_header: Optional[str]) -> bool:
        if not signature_header: return False
        secret_bytes = (self.secret or "").encode()
        computed = hmac.new(secret_bytes, body, hashlib.sha512).hexdigest()
        return hmac.compare_digest(computed, signature_header)

paystack_client = PaystackClient()
