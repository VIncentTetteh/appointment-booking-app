import httpx
import logging

logger = logging.getLogger(__name__)

WHATSAPP_URL = "https://graph.facebook.com/v17.0/YOUR_WHATSAPP_ID/messages"
WHATSAPP_TOKEN = "REPLACE_WITH_TOKEN"


async def send_whatsapp(phone: str, message: str) -> bool:
    headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}
    payload = {
        "messaging_product": "whatsapp",
        "to": phone,
        "type": "text",
        "text": {"body": message},
    }

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(WHATSAPP_URL, json=payload, headers=headers)
            logger.info("WA: %s", r.text)
            return r.status_code == 200
    except Exception:
        logger.exception("whatsapp message fail")
        return False
