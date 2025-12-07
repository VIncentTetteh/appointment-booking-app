# app/services/holiday_service.py
"""
Holiday Service

Responsibilities:
- Create / list / delete business holidays
- Prevent duplicate holidays for same business/date
- Permission checks (owner/admin)
- Date-range listing
"""

from typing import List, Optional
from datetime import date
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, delete, func
from sqlalchemy.exc import IntegrityError

from app.models.holiday import Holiday
from app.models.business import Business
from app.models.user import User, RoleEnum
from app.utils.exceptions import NotFound, Forbidden

logger = logging.getLogger(__name__)


class HolidayServiceError(Exception):
    pass


class HolidayService:
    # -------------------------
    # Create
    # -------------------------
    async def create_holiday(self, db: AsyncSession, business_id: int, actor_id: Optional[int], hol_date: date) -> Holiday:
        """
        Create a holiday for a business on hol_date.
        Reject duplicate dates.
        """
        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")

        if not await self._is_owner_or_admin(db, actor_id, biz.owner_id):
            raise Forbidden("not allowed to manage holidays")

        # prevent duplicates
        qh = await db.execute(select(Holiday).where(Holiday.business_id == business_id, Holiday.date == hol_date))
        exists = qh.scalar_one_or_none()
        if exists:
            raise HolidayServiceError("holiday already exists on that date")

        h = Holiday(business_id=business_id, date=hol_date)
        db.add(h)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(h)
        except IntegrityError as exc:
            await db.rollback()
            logger.exception("error creating holiday: %s", exc)
            raise HolidayServiceError("failed creating holiday") from exc

        return h

    # -------------------------
    # List
    # -------------------------
    async def list_holidays(self, db: AsyncSession, business_id: int, from_date: Optional[date] = None, to_date: Optional[date] = None) -> List[Holiday]:
        stmt = select(Holiday).where(Holiday.business_id == business_id)
        if from_date:
            stmt = stmt.where(Holiday.date >= from_date)
        if to_date:
            stmt = stmt.where(Holiday.date <= to_date)
        stmt = stmt.order_by(Holiday.date)
        rs = await db.execute(stmt)
        return rs.scalars().all()

    # -------------------------
    # Delete
    # -------------------------
    async def delete_holiday(self, db: AsyncSession, holiday_id: int, actor_id: Optional[int]) -> bool:
        q = await db.execute(select(Holiday).where(Holiday.id == holiday_id))
        h = q.scalar_one_or_none()
        if not h:
            raise NotFound("holiday not found")

        q2 = await db.execute(select(Business).where(Business.id == h.business_id))
        biz = q2.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")

        if not await self._is_owner_or_admin(db, actor_id, biz.owner_id):
            raise Forbidden("not allowed to delete holiday")

        await db.execute(delete(Holiday).where(Holiday.id == holiday_id))
        await db.commit()
        return True

    # -------------------------
    # Permission helpers
    # -------------------------
    async def _is_admin(self, db: AsyncSession, user_id: Optional[int]) -> bool:
        if not user_id:
            return False
        q = await db.execute(select(User).where(User.id == user_id))
        u = q.scalar_one_or_none()
        return bool(u and u.role == RoleEnum.admin)

    async def _is_owner_or_admin(self, db: AsyncSession, user_id: Optional[int], owner_id: int) -> bool:
        if await self._is_admin(db, user_id):
            return True
        return bool(user_id and int(user_id) == int(owner_id))


# exported singleton
holiday_service = HolidayService()
