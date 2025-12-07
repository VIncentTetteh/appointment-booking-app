# File: app/services/staff_service.py
"""
Staff Service - full production-grade implementation.

Features:
- Create staff (link to existing user or create placeholder user + invite OTP)
- Read single staff, list staff for business with search/pagination
- Update staff (display_name, phone, is_active)
- Soft delete / hard delete (admin)
- Assign / remove services for a staff (ensures service & staff belong to same business)
- Invite staff via OTP (creates user if needed, sends OTP invite)
- Permission checks: only business owner or platform admin can manage staff

Dependencies:
- models: Staff, StaffService (mapping), Service, Business, User, OTP
- services: otp_service
- utils: normalize_ghana_phone, send_sms
"""

from typing import Optional, List, Tuple, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, insert, delete, and_, or_, func
from sqlalchemy.exc import IntegrityError
from datetime import datetime
import logging

from app.models.staff import Staff
from app.models.staff import StaffService as StaffServiceModel
from app.models.service import Service
from app.models.business import Business
from app.models.user import User, RoleEnum
from app.models.otp import OTP
from app.services.otp_service import otp_service, OTPServiceError
from app.utils.phone_utils import normalize_ghana_phone
from app.utils.sms_utils import send_sms
from app.utils.pagination import PaginationParams
from app.utils.exceptions import NotFound, Forbidden, Conflict
from app.core.security import hash_password
from app.core.config import settings

logger = logging.getLogger(__name__)


class StaffServiceError(Exception):
    pass


class StaffService:
    """
    Staff management service.
    """

    # -------------------------
    # Create / Invite / Link
    # -------------------------
    async def create_staff(
        self,
        db: AsyncSession,
        business_id: int,
        actor_id: Optional[int],
        display_name: str,
        phone: Optional[str] = None,
        user_id: Optional[int] = None,
        invite: bool = False,
    ) -> Staff:
        """
        Create a staff row for a business. If user_id provided, link staff to that user.
        If invite=True and user_id is None: create placeholder user (no password) and send OTP invite.
        Only business owner or admin may create staff.
        """
        # validate business
        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")

        # permission
        if not await self._is_owner_or_admin(db, actor_id, biz.owner_id):
            raise Forbidden("not allowed to add staff")

        # normalize phone if provided
        if phone:
            try:
                phone = normalize_ghana_phone(phone)
            except Exception:
                logger.debug("phone normalization failed for new staff, storing raw: %s", phone)

        # if user_id provided, ensure user exists
        linked_user = None
        if user_id:
            q = await db.execute(select(User).where(User.id == user_id))
            linked_user = q.scalar_one_or_none()
            if not linked_user:
                raise NotFound("user to link not found")

        # optionally create placeholder user and send invite
        created_user = None
        if invite and not user_id:
            # create minimal user with no password (they must set via OTP)
            new_user = User(email=None, phone=phone, full_name=display_name, hashed_password=None, role=RoleEnum.staff, is_active=True, is_verified=False)
            db.add(new_user)
            try:
                await db.flush()
            except IntegrityError:
                await db.rollback()
                # fallback: try to find existing by phone/email
                existing = None
                if phone:
                    q = await db.execute(select(User).where(User.phone == phone))
                    existing = q.scalar_one_or_none()
                if existing:
                    created_user = existing
                else:
                    raise StaffServiceError("failed to create user for invite")
            else:
                await db.commit()
                await db.refresh(new_user)
                created_user = new_user
            # send OTP invite
            try:
                await otp_service.generate_and_send_otp(db, created_user.id, purpose="invite", send_via="sms", expiry_minutes=30)
            except Exception:
                logger.exception("failed sending invite OTP to new user")

        # decide final user link
        final_user_id = user_id or (created_user.id if created_user else None)

        staff = Staff(user_id=final_user_id, business_id=business_id, display_name=display_name, phone=phone, is_active=True)
        db.add(staff)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(staff)
        except IntegrityError as exc:
            await db.rollback()
            logger.exception("db error creating staff: %s", exc)
            raise StaffServiceError("failed creating staff") from exc

        return staff

    async def invite_staff_via_otp(self, db: AsyncSession, business_id: int, actor_id: Optional[int], phone: Optional[str] = None, email: Optional[str] = None, display_name: Optional[str] = None) -> Tuple[User, Staff]:
        """
        Invite a staff by phone or email:
        - Ensure business exists and permission
        - If user exists (by phone or email), create staff linked to user
        - Else create a new user (no password), send invite OTP, create staff linked to new user
        Returns (user, staff)
        """
        if not phone and not email:
            raise StaffServiceError("phone or email required to invite")

        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")
        if not await self._is_owner_or_admin(db, actor_id, biz.owner_id):
            raise Forbidden("not allowed to invite staff")

        # try find existing user
        existing = None
        if phone:
            try:
                phone_norm = normalize_ghana_phone(phone)
            except Exception:
                phone_norm = phone
            q = await db.execute(select(User).where(User.phone == phone_norm))
            existing = q.scalar_one_or_none()
        if not existing and email:
            q = await db.execute(select(User).where(User.email == email))
            existing = q.scalar_one_or_none()

        if existing:
            # create staff linked to existing user
            staff = Staff(user_id=existing.id, business_id=business_id, display_name=display_name or existing.full_name or "Staff")
            db.add(staff)
            await db.flush()
            await db.commit()
            await db.refresh(staff)
            return existing, staff

        # create new user (placeholder) and staff, send OTP
        user = User(email=email, phone=(phone_norm if phone else None), full_name=display_name, hashed_password=None, role=RoleEnum.staff, is_active=True, is_verified=False)
        db.add(user)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            # try to re-query
            q = await db.execute(select(User).where(or_(User.phone == phone_norm if phone else False, User.email == email if email else False)))
            user = q.scalar_one_or_none()
            if not user:
                raise StaffServiceError("failed creating user for invite")
        else:
            await db.commit()
            await db.refresh(user)

        # send OTP
        try:
            await otp_service.generate_and_send_otp(db, user.id, purpose="invite", send_via="sms", expiry_minutes=30)
        except Exception:
            logger.exception("failed sending invite OTP during staff invite")

        # create staff linked to new user
        staff = Staff(user_id=user.id, business_id=business_id, display_name=display_name or user.full_name or "Staff", phone=(phone_norm if phone else None), is_active=True)
        db.add(staff)
        await db.flush()
        await db.commit()
        await db.refresh(staff)
        return user, staff

    # -------------------------
    # Read / List
    # -------------------------
    async def get_staff_by_id(self, db: AsyncSession, staff_id: int) -> Staff:
        q = await db.execute(select(Staff).where(Staff.id == staff_id))
        staff = q.scalar_one_or_none()
        if not staff:
            raise NotFound("staff not found")
        return staff

    async def list_staff_for_business(
        self,
        db: AsyncSession,
        business_id: int,
        q_text: Optional[str] = None,
        pagination: Optional[PaginationParams] = None,
        active_only: bool = True,
    ) -> Tuple[List[Staff], int]:
        stmt = select(Staff).where(Staff.business_id == business_id)
        if active_only:
            stmt = stmt.where(Staff.is_active == True)
        if q_text:
            like = f"%{q_text}%"
            stmt = stmt.where(or_(Staff.display_name.ilike(like), Staff.phone.ilike(like)))
        # total count
        count_q = await db.execute(select(func.count()).select_from(stmt.subquery()))
        total = int(count_q.scalar_one())
        if pagination:
            stmt = stmt.offset(pagination.offset).limit(pagination.size)
        else:
            stmt = stmt.limit(200)
        rs = await db.execute(stmt)
        rows = rs.scalars().all()
        return rows, total

    # -------------------------
    # Update / Delete
    # -------------------------
    async def update_staff(self, db: AsyncSession, staff_id: int, actor_id: Optional[int], data: Dict[str, Any]) -> Staff:
        q = await db.execute(select(Staff).where(Staff.id == staff_id))
        staff = q.scalar_one_or_none()
        if not staff:
            raise NotFound("staff not found")

        # permission: owner of business or admin
        if not await self._is_owner_or_admin_by_staff(db, actor_id, staff_id):
            raise Forbidden("not allowed to update staff")

        # allowed updates: display_name, phone, is_active
        if "display_name" in data:
            staff.display_name = data["display_name"]
        if "phone" in data:
            try:
                staff.phone = normalize_ghana_phone(data["phone"])
            except Exception:
                staff.phone = data["phone"]
        if "is_active" in data:
            staff.is_active = bool(data["is_active"])

        # link/unlink user
        if "user_id" in data:
            new_uid = data["user_id"]
            if new_uid:
                q2 = await db.execute(select(User).where(User.id == int(new_uid)))
                u = q2.scalar_one_or_none()
                if not u:
                    raise NotFound("user to link not found")
                staff.user_id = int(new_uid)
            else:
                staff.user_id = None

        db.add(staff)
        await db.commit()
        await db.refresh(staff)
        return staff

    async def delete_staff(self, db: AsyncSession, staff_id: int, actor_id: Optional[int], hard: bool = False) -> bool:
        q = await db.execute(select(Staff).where(Staff.id == staff_id))
        staff = q.scalar_one_or_none()
        if not staff:
            raise NotFound("staff not found")

        if not await self._is_owner_or_admin_by_staff(db, actor_id, staff_id):
            raise Forbidden("not allowed to delete staff")

        if hard:
            # only admin may hard delete
            if not await self._is_admin(db, actor_id):
                raise Forbidden("only admin may hard delete staff")
            await db.execute(delete(Staff).where(Staff.id == staff_id))
            await db.commit()
            return True

        # soft delete: mark inactive
        staff.is_active = False
        db.add(staff)
        await db.commit()
        return True

    # -------------------------
    # Staff <-> Service assignments
    # -------------------------
    async def assign_service_to_staff(self, db: AsyncSession, staff_id: int, service_id: int, actor_id: Optional[int]) -> StaffServiceModel:
        # load staff and service
        q = await db.execute(select(Staff).where(Staff.id == staff_id))
        staff = q.scalar_one_or_none()
        if not staff:
            raise NotFound("staff not found")
        q2 = await db.execute(select(Service).where(Service.id == service_id))
        svc = q2.scalar_one_or_none()
        if not svc:
            raise NotFound("service not found")

        # ensure both belong to same business
        if staff.business_id != svc.business_id:
            raise StaffServiceError("staff and service belong to different businesses")

        # permission check: owner or admin
        if not await self._is_owner_or_admin(db, actor_id, staff.business_id):
            raise Forbidden("not allowed to assign services")

        # ensure unique mapping
        exists_q = await db.execute(select(StaffServiceModel).where(StaffServiceModel.staff_id == staff_id, StaffServiceModel.service_id == service_id))
        exists = exists_q.scalar_one_or_none()
        if exists:
            return exists

        mapping = StaffServiceModel(staff_id=staff_id, service_id=service_id)
        db.add(mapping)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(mapping)
        except IntegrityError:
            await db.rollback()
            q3 = await db.execute(select(StaffServiceModel).where(StaffServiceModel.staff_id == staff_id, StaffServiceModel.service_id == service_id))
            mapping = q3.scalar_one_or_none()
            if mapping:
                return mapping
            raise StaffServiceError("failed assigning service to staff")

        return mapping

    async def remove_service_from_staff(self, db: AsyncSession, staff_id: int, service_id: int, actor_id: Optional[int]) -> bool:
        q = await db.execute(select(Staff).where(Staff.id == staff_id))
        staff = q.scalar_one_or_none()
        if not staff:
            raise NotFound("staff not found")
        q2 = await db.execute(select(Service).where(Service.id == service_id))
        svc = q2.scalar_one_or_none()
        if not svc:
            raise NotFound("service not found")
        if staff.business_id != svc.business_id:
            raise StaffServiceError("staff and service belong to different businesses")
        if not await self._is_owner_or_admin(db, actor_id, staff.business_id):
            raise Forbidden("not allowed to remove service assignment")
        await db.execute(delete(StaffServiceModel).where(StaffServiceModel.staff_id == staff_id, StaffServiceModel.service_id == service_id))
        await db.commit()
        return True

    # -------------------------
    # Helpers / permissions
    # -------------------------
    async def _is_admin(self, db: AsyncSession, user_id: Optional[int]) -> bool:
        if not user_id:
            return False
        q = await db.execute(select(User).where(User.id == user_id))
        u = q.scalar_one_or_none()
        return bool(u and u.role == RoleEnum.admin)

    async def _is_owner_of_business(self, db: AsyncSession, user_id: Optional[int], business_id: int) -> bool:
        if not user_id:
            return False
        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        return bool(biz and biz.owner_id == user_id)

    async def _is_owner_or_admin(self, db: AsyncSession, user_id: Optional[int], business_id: int) -> bool:
        if await self._is_admin(db, user_id):
            return True
        return await self._is_owner_of_business(db, user_id, business_id)

    async def _is_owner_or_admin_by_staff(self, db: AsyncSession, user_id: Optional[int], staff_id: int) -> bool:
        q = await db.execute(select(Staff).where(Staff.id == staff_id))
        s = q.scalar_one_or_none()
        if not s:
            return False
        return await self._is_owner_or_admin(db, user_id, s.business_id)


# singleton instance
staff_service = StaffService()
