import hmac, hashlib
from app.core.config import settings


def verify_paystack_signature(body: bytes, signature: str):
    if not signature:
        return False
    hashed = hmac.new(settings.PAYSTACK_SECRET.encode(), body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(hashed, signature)
