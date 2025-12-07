# File: app/services/otp_service.py
from datetime import datetime
from typing import Tuple, Optional
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from sqlalchemy.exc import NoResultFound

from app.models.otp import OTP
from app.models.user import User
from app.utils.otp_utils import generate_otp, otp_expiry
from app.utils.sms_utils import send_sms
from app.utils.phone_utils import normalize_ghana_phone

logger = logging.getLogger(__name__)


class OTPServiceError(Exception):
    pass


class OTPService:
    """
    Service to create, send, and validate OTPs.
    OTPs are stored in the `otps` table (model OTP).
    """

    async def generate_and_send_otp(
        self,
        db: AsyncSession,
        user_id: int,
        purpose: str = "registration",
        code_len: int = 6,
        send_via: str = "sms",
        expiry_minutes: int = 10,
    ) -> Tuple[int, str]:
        """
        Create an OTP row and attempt to send it by SMS.
        Returns (otp_id, masked_code) where masked_code is short for debugging (not for production).
        """
        # fetch user phone
        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise OTPServiceError("user not found")

        code = generate_otp(code_len)
        expires_at = otp_expiry(expiry_minutes)

        otp = OTP(user_id=user_id, code=code, purpose=purpose, expires_at=expires_at, is_used=False)
        db.add(otp)
        await db.flush()  # obtain id
        await db.commit()
        await db.refresh(otp)

        masked = f"{code[:2]}{'*'*(len(code)-4)}{code[-2:]}" if len(code) >= 6 else "****"

        # Attempt to send via SMS if phone available
        if send_via == "sms" and user.phone:
            try:
                # normalize phone for Ghana; fall back to raw if normalization fails
                try:
                    to_phone = normalize_ghana_phone(user.phone)
                except Exception:
                    to_phone = user.phone
                message = f"Your verification code is {code}. It expires in {expiry_minutes} minutes."
                ok = await send_sms(to_phone, message)
                logger.info("OTP sms sent ok=%s for user=%s otp_id=%s", ok, user_id, otp.id)
            except Exception as e:
                logger.exception("Failed sending OTP SMS: %s", e)
        else:
            logger.debug("No SMS sent for OTP (send_via=%s, phone=%s)", send_via, user.phone)

        return otp.id, masked

    async def _fetch_latest_unused_otp(self, db: AsyncSession, user_id: int, purpose: str, code: str) -> Optional[OTP]:
        q = await db.execute(
            select(OTP)
            .where(OTP.user_id == user_id, OTP.purpose == purpose, OTP.code == code, OTP.is_used == False)
            .order_by(desc(OTP.created_at))
            .limit(1)
        )
        otp = q.scalar_one_or_none()
        return otp

    async def verify_otp(self, db: AsyncSession, user_id: int, code: str, purpose: str = "registration") -> bool:
        """
        Verify OTP: must exist, match purpose, not used, and not expired.
        On success mark is_used=True and commit.
        """
        otp = await self._fetch_latest_unused_otp(db, user_id, purpose, code)
        if not otp:
            raise OTPServiceError("invalid or expired code")

        # expiration check
        now = datetime.utcnow()
        if otp.expires_at and otp.expires_at < now:
            raise OTPServiceError("code expired")

        # mark used
        otp.is_used = True
        db.add(otp)
        await db.commit()
        await db.refresh(otp)
        logger.info("OTP verified for user=%s purpose=%s otp_id=%s", user_id, purpose, otp.id)
        return True


# singleton instance
otp_service = OTPService()
