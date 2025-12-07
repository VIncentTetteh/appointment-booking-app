import httpx
import logging

logger = logging.getLogger(__name__)

SENDGRID_API_KEY = "REPLACE_ME"


async def send_email(to: str, subject: str, body: str) -> bool:
    url = "https://api.sendgrid.com/v3/mail/send"
    payload = {
        "personalizations": [{"to": [{"email": to}]}],
        "from": {"email": "no-reply@appointments.com"},
        "subject": subject,
        "content": [{"type": "text/plain", "value": body}],
    }

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(url, json=payload, headers={"Authorization": f"Bearer {SENDGRID_API_KEY}"})
            logger.info("EMAIL SENDGRID RESP: %s", r.text)
            return r.status_code in (200, 202)
    except Exception as e:
        logger.error("Email failure: %s", e)
        return False
