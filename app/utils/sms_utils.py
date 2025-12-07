import httpx
import logging
from app.core.config import settings

logger = logging.getLogger(__name__)


async def send_sms(phone: str, message: str) -> bool:
    """Generic SMS sender (Termii compatible)."""
    url = "https://api.ng.termii.com/api/sms/send"
    payload = {
        "api_key": settings.SMS_PROVIDER_API_KEY,
        "to": phone,
        "from": "Appointments",
        "sms": message,
        "type": "plain",
        "channel": "generic",
    }

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(url, json=payload)
            logger.info("SMS response: %s", r.text)
            return r.status_code == 200
    except Exception as e:
        logger.exception("SMS failed: %s", e)
        return False
