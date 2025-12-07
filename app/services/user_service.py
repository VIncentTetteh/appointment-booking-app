# File: app/services/user_service.py
"""
Full production-grade User Service for the Appointments platform.

Responsibilities:
- Create users (owner/staff/client/admin)
- Safe updates and soft-delete
- List/search with pagination
- Link staff profiles and businesses
- Invite users (OTP + SMS)
- Password reset helpers
- Role assignment & checks

This service depends on:
- models: User, Staff, OTP, Business
- utils: hash_password, verify_password, generate_otp, otp_service, sms_utils, pagination
- SQLAlchemy async session
"""

from typing import Optional, List, Dict, Any, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, or_, and_, func
from sqlalchemy.exc import IntegrityError
from datetime import datetime, timedelta
import logging

from app.models.user import User, RoleEnum
from app.models.staff import Staff
from app.models.business import Business
from app.models.otp import OTP
from app.utils.pagination import PaginationParams
from app.core.security import hash_password, verify_password
from app.services.otp_service import otp_service, OTPServiceError
from app.utils.phone_utils import normalize_ghana_phone
from app.utils.sms_utils import send_sms
from app.utils.exceptions import NotFound, Conflict, Forbidden
from app.core.config import settings

logger = logging.getLogger(__name__)


class UserServiceError(Exception):
    pass


class UserService:
    """
    Async user service with high-level user operations.
    """

    # -------------------------
    # Create & registration
    # -------------------------
    async def create_user(
        self,
        db: AsyncSession,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        password: Optional[str] = None,
        full_name: Optional[str] = None,
        role: RoleEnum = RoleEnum.client,
        send_invite: bool = False,
    ) -> User:
        """
        Create a user. Password optional (if omitted, user should use OTP invite reset).
        Raises Conflict if email/phone exists.
        """
        if not email and not phone:
            raise UserServiceError("email or phone required")

        # Normalize phone for storage if provided
        if phone:
            try:
                phone = normalize_ghana_phone(phone)
            except Exception:
                # keep raw but log
                logger.debug("phone normalization failed, storing raw phone: %s", phone)

        hashed = hash_password(password) if password else None

        new_user = User(
            email=email,
            phone=phone,
            full_name=full_name,
            hashed_password=hashed,
            role=role,
            is_active=True,
            is_verified=False
        )

        db.add(new_user)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(new_user)
        except IntegrityError as exc:
            await db.rollback()
            logger.debug("IntegrityError creating user: %s", exc)
            raise Conflict("user with that email or phone already exists")

        # Optionally send invite OTP for account activation / password set
        if send_invite:
            try:
                await otp_service.generate_and_send_otp(db, new_user.id, purpose="invite", send_via="sms", expiry_minutes=30)
            except Exception as e:
                logger.exception("failed sending invite OTP: %s", e)

        return new_user

    # -------------------------
    # Read / Query
    # -------------------------
    async def get_user_by_id(self, db: AsyncSession, user_id: int) -> User:
        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise NotFound("user not found")
        return user

    async def get_user_by_email_or_phone(self, db: AsyncSession, identifier: str) -> Optional[User]:
        # try normalize phone
        phone_val = None
        try:
            phone_val = normalize_ghana_phone(identifier)
        except Exception:
            phone_val = identifier
        q = await db.execute(select(User).where(or_(User.email == identifier, User.phone == phone_val)))
        return q.scalar_one_or_none()

    async def list_users(
        self,
        db: AsyncSession,
        q_text: Optional[str] = None,
        role: Optional[RoleEnum] = None,
        active_only: bool = True,
        pagination: Optional[PaginationParams] = None,
    ) -> Tuple[List[User], int]:
        """
        List users with optional search and pagination.
        Returns (users, total_count).
        """
        stmt = select(User)
        filters = []
        if active_only:
            filters.append(User.is_active == True)
        if role:
            filters.append(User.role == role)
        if q_text:
            like = f"%{q_text}%"
            filters.append(or_(User.full_name.ilike(like), User.email.ilike(like), User.phone.ilike(like)))
        if filters:
            stmt = stmt.where(and_(*filters))

        total_q = await db.execute(select(func.count()).select_from(stmt.subquery()))
        total = int(total_q.scalar_one())

        if pagination:
            stmt = stmt.offset(pagination.offset).limit(pagination.size)
        else:
            stmt = stmt.limit(100)

        rs = await db.execute(stmt)
        users = rs.scalars().all()
        return users, total

    # -------------------------
    # Update
    # -------------------------
    async def update_user(
        self,
        db: AsyncSession,
        user_id: int,
        updater_id: Optional[int],
        data: Dict[str, Any],
    ) -> User:
        """
        Update user fields allowed: full_name, phone, email, is_active, role.
        Only admins can change role or is_active for others.
        """
        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise NotFound("user not found")

        # Role change permission
        if "role" in data and data["role"] != user.role:
            # only admin allowed to change roles (or self? No)
            if not await self._is_admin(db, updater_id):
                raise Forbidden("insufficient permissions to change role")

        if "is_active" in data and data["is_active"] != user.is_active:
            if not await self._is_admin(db, updater_id):
                raise Forbidden("insufficient permissions to change active status")

        if "phone" in data and data["phone"]:
            try:
                data["phone"] = normalize_ghana_phone(data["phone"])
            except Exception:
                logger.debug("phone normalization failed during update: %s", data["phone"])

        # apply allowed fields
        allowed = {"full_name", "phone", "email", "is_active", "role"}
        for k, v in data.items():
            if k in allowed:
                setattr(user, k, v)

        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user

    # -------------------------
    # Password helpers
    # -------------------------
    async def change_password(self, db: AsyncSession, user_id: int, current_password: str, new_password: str) -> bool:
        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise NotFound("user not found")
        if not user.hashed_password or not verify_password(current_password, user.hashed_password):
            raise Forbidden("current password incorrect")
        user.hashed_password = hash_password(new_password)
        db.add(user)
        await db.commit()
        return True

    async def reset_password_with_otp(self, db: AsyncSession, user_id: int, otp_code: str, new_password: str) -> bool:
        try:
            ok = await otp_service.verify_otp(db, user_id, otp_code, purpose="password_reset")
        except OTPServiceError as e:
            raise Forbidden(str(e))
        if not ok:
            raise Forbidden("invalid or expired otp")
        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise NotFound("user not found")
        user.hashed_password = hash_password(new_password)
        db.add(user)
        await db.commit()
        return True

    # -------------------------
    # Soft delete / Hard delete
    # -------------------------
    async def deactivate_user(self, db: AsyncSession, user_id: int, actor_id: Optional[int]) -> bool:
        """
        Soft deactivate (is_active=False). Only admin can deactivate others.
        """
        if not await self._is_admin(db, actor_id):
            raise Forbidden("only admins may deactivate users")
        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise NotFound("user not found")
        user.is_active = False
        db.add(user)
        await db.commit()
        return True

    async def delete_user_hard(self, db: AsyncSession, user_id: int, actor_id: Optional[int]) -> bool:
        """
        Permanently delete a user. Admin-only operation.
        """
        if not await self._is_admin(db, actor_id):
            raise Forbidden("only admins may delete users")
        await db.execute(delete(User).where(User.id == user_id))
        await db.commit()
        return True

    # -------------------------
    # Staff helpers & linking
    # -------------------------
    async def create_staff_profile(self, db: AsyncSession, business_id: int, user_id: Optional[int], display_name: str, phone: Optional[str] = None) -> Staff:
        """
        Create a Staff row for a business and optionally link to a User.
        Business must exist.
        """
        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")
        staff = Staff(user_id=user_id, business_id=business_id, display_name=display_name, phone=phone)
        db.add(staff)
        await db.flush()
        await db.commit()
        await db.refresh(staff)
        return staff

    async def link_user_to_staff(self, db: AsyncSession, user_id: int, staff_id: int, actor_id: Optional[int]) -> Staff:
        """
        Link an existing user to a staff row (owner or admin required).
        """
        # check actor permission: actor must be admin or owner of business
        s_q = await db.execute(select(Staff).where(Staff.id == staff_id))
        staff = s_q.scalar_one_or_none()
        if not staff:
            raise NotFound("staff not found")

        if not await self._is_admin_or_business_owner(db, actor_id, staff.business_id):
            raise Forbidden("not allowed to link staff")

        # ensure user exists
        u_q = await db.execute(select(User).where(User.id == user_id))
        user = u_q.scalar_one_or_none()
        if not user:
            raise NotFound("user not found")

        staff.user_id = user.id
        db.add(staff)
        await db.commit()
        await db.refresh(staff)
        return staff

    # -------------------------
    # Invite flow (OTP-based invite)
    # -------------------------
    async def invite_user(self, db: AsyncSession, email: Optional[str], phone: Optional[str], inviter_id: Optional[int], role: RoleEnum = RoleEnum.staff) -> User:
        """
        Invite a user (create minimal user if not exists) and send OTP invite for account activation.
        """
        if not email and not phone:
            raise UserServiceError("email or phone required")

        # prefer existing
        existing = None
        if email:
            existing = await self.get_user_by_email_or_phone(db, email)
        if not existing and phone:
            existing = await self.get_user_by_email_or_phone(db, phone)

        if existing:
            # send invite OTP anyway
            try:
                await otp_service.generate_and_send_otp(db, existing.id, purpose="invite", expiry_minutes=30)
            except Exception:
                logger.exception("failed sending invite otp to existing user")
            return existing

        # create user without password and send invite
        user = await self.create_user(db, email=email, phone=phone, password=None, full_name=None, role=role, send_invite=False)
        try:
            await otp_service.generate_and_send_otp(db, user.id, purpose="invite", expiry_minutes=30)
        except Exception:
            logger.exception("failed sending invite otp")
        return user

    # -------------------------
    # Utility / permission helpers
    # -------------------------
    async def _is_admin(self, db: AsyncSession, user_id: Optional[int]) -> bool:
        if not user_id:
            return False
        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        return bool(user and user.role == RoleEnum.admin)

    async def _is_business_owner(self, db: AsyncSession, user_id: Optional[int], business_id: int) -> bool:
        if not user_id:
            return False
        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        return bool(biz and biz.owner_id == user_id)

    async def _is_admin_or_business_owner(self, db: AsyncSession, user_id: Optional[int], business_id: int) -> bool:
        if await self._is_admin(db, user_id):
            return True
        return await self._is_business_owner(db, user_id, business_id)


# singleton instance
user_service = UserService()
