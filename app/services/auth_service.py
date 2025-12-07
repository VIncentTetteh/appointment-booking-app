from typing import Optional, Dict, Any
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_
from sqlalchemy.exc import IntegrityError

from app.models.user import User, RoleEnum
from app.models.otp import OTP
from app.services.otp_service import otp_service, OTPServiceError
from app.core.security import hash_password, verify_password, create_access_token, create_refresh_token, decode_token
from app.utils.otp_utils import generate_otp  # used only for fallback (not required)
from app.core.config import settings

logger = logging.getLogger(__name__)


class AuthServiceError(Exception):
    pass


class AuthService:
    """
    Authentication service:
      - register_user -> creates user + issues registration OTP
      - verify_registration_otp -> validate otp and mark user verified
      - login -> validate credentials and return tokens
      - refresh_tokens -> rotation for access token
      - password reset flow via OTP
    """

    async def register_user(self, db: AsyncSession, email: Optional[str], phone: Optional[str], password: str, role: RoleEnum = RoleEnum.owner) -> User:
        """
        Create user and issue registration OTP.
        """
        if not email and not phone:
            raise AuthServiceError("email or phone required")

        # check duplicates by email or phone
        q = await db.execute(select(User).where(or_(User.email == email if email else False, User.phone == phone if phone else False)))
        exists = q.scalar_one_or_none()
        if exists:
            raise AuthServiceError("user already exists")

        user = User(email=email, phone=phone, hashed_password=hash_password(password), role=role)
        db.add(user)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(user)
        except IntegrityError as exc:
            await db.rollback()
            logger.exception("Integrity error creating user")
            raise AuthServiceError("failed creating user") from exc

        # send OTP for verification
        try:
            await otp_service.generate_and_send_otp(db, user.id, purpose="registration")
        except Exception as e:
            logger.exception("failed to generate/send OTP during registration: %s", e)

        return user

    async def verify_registration_otp(self, db: AsyncSession, user_id: int, code: str) -> bool:
        """
        Verify OTP and mark user as verified.
        """
        try:
            ok = await otp_service.verify_otp(db, user_id, code, purpose="registration")
        except OTPServiceError as e:
            raise AuthServiceError(str(e))
        if not ok:
            raise AuthServiceError("could not verify otp")

        # mark user verified
        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise AuthServiceError("user not found")
        user.is_verified = True
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return True

    async def login(self, db: AsyncSession, identifier: str, password: str) -> Dict[str, Any]:
        """
        identifier: email or phone
        returns tokens dict
        """
        q = await db.execute(select(User).where((User.email == identifier) | (User.phone == identifier)))
        user = q.scalar_one_or_none()
        if not user:
            raise AuthServiceError("invalid credentials")

        if not verify_password(password, user.hashed_password):
            raise AuthServiceError("invalid credentials")

        if not user.is_active:
            raise AuthServiceError("user is not active")

        # create tokens
        access = create_access_token(str(user.id), expires_minutes=int(settings.ACCESS_TOKEN_EXPIRE_MINUTES))
        refresh = create_refresh_token(str(user.id), expires_days=int(settings.REFRESH_TOKEN_EXPIRE_DAYS))
        return {"access_token": access, "refresh_token": refresh, "token_type": "bearer", "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES}

    async def refresh_access_token(self, db: AsyncSession, refresh_token: str) -> Dict[str, Any]:
        """
        Validate refresh token, then issue new access token.
        """
        payload = decode_token(refresh_token)
        if not payload:
            raise AuthServiceError("invalid token")
        # optional: verify token type and expiry enforcement
        # require payload 'type' equals 'refresh' if encoded that way
        user_id = payload.get("sub")
        if not user_id:
            raise AuthServiceError("invalid token payload")

        q = await db.execute(select(User).where(User.id == int(user_id)))
        user = q.scalar_one_or_none()
        if not user:
            raise AuthServiceError("user not found")

        access = create_access_token(str(user.id), expires_minutes=int(settings.ACCESS_TOKEN_EXPIRE_MINUTES))
        refresh = create_refresh_token(str(user.id), expires_days=int(settings.REFRESH_TOKEN_EXPIRE_DAYS))
        return {"access_token": access, "refresh_token": refresh, "token_type": "bearer", "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES}

    async def initiate_password_reset(self, db: AsyncSession, email_or_phone: str) -> bool:
        """
        Create and send password reset OTP for user matched by email or phone.
        """
        q = await db.execute(select(User).where((User.email == email_or_phone) | (User.phone == email_or_phone)))
        user = q.scalar_one_or_none()
        if not user:
            # do not reveal existence to caller — respond as if OK
            logger.info("password reset requested for non-existing identity: %s", email_or_phone)
            return True

        # create password reset OTP
        try:
            await otp_service.generate_and_send_otp(db, user.id, purpose="password_reset")
        except Exception as e:
            logger.exception("failed to generate/send password reset OTP: %s", e)
        return True

    async def reset_password(self, db: AsyncSession, user_id: int, code: str, new_password: str) -> bool:
        """
        Validate OTP then update user's password.
        """
        try:
            ok = await otp_service.verify_otp(db, user_id, code, purpose="password_reset")
        except OTPServiceError as e:
            raise AuthServiceError(str(e))
        if not ok:
            raise AuthServiceError("invalid otp")

        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise AuthServiceError("user not found")
        user.hashed_password = hash_password(new_password)
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return True


# singleton instance
auth_service = AuthService()