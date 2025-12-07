# app/services/operating_hours_service.py
"""
Operating Hours Service

Responsibilities:
- Create / update / delete / list operating hours for a business
- Validate weekday (0..6), time strings, non-overlapping intervals per weekday
- Permission checks (business owner or admin)
- Safe DB operations (async SQLAlchemy)
"""

from typing import List, Optional, Dict, Any
from datetime import time
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, delete
from sqlalchemy.exc import IntegrityError

from app.models.operating_hours import OperatingHours
from app.models.business import Business
from app.models.user import User, RoleEnum
from app.utils.time_helpers import parse_time_str
from app.utils.exceptions import NotFound, Forbidden
from app.core.config import settings

logger = logging.getLogger(__name__)


class OperatingHoursServiceError(Exception):
    pass


class OperatingHoursService:
    # -------------------------
    # Create
    # -------------------------
    async def create_operating_hour(
        self,
        db: AsyncSession,
        business_id: int,
        actor_id: Optional[int],
        weekday: int,
        open_time: str,
        close_time: str,
        is_closed: bool = False,
    ) -> OperatingHours:
        """
        Create an operating hours entry for business on given weekday.
        Validates weekday (0..6), HH:MM format and non-overlap with existing hours.
        Requires owner or admin privileges.
        """
        # business exists
        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")

        # permission
        if not await self._is_owner_or_admin(db, actor_id, biz.owner_id):
            raise Forbidden("not allowed to manage operating hours")

        # validate weekday
        if not isinstance(weekday, int) or weekday < 0 or weekday > 6:
            raise OperatingHoursServiceError("weekday must be integer 0..6")

        # validate time format
        if not is_closed:
            try:
                s = parse_time_str(open_time)
                e = parse_time_str(close_time)
            except Exception:
                raise OperatingHoursServiceError("invalid time format (expected HH:MM)")

            if (e.hour, e.minute) <= (s.hour, s.minute):
                raise OperatingHoursServiceError("close_time must be after open_time")

        # ensure no overlap with existing entries on same weekday
        existing_q = await db.execute(
            select(OperatingHours).where(OperatingHours.business_id == business_id, OperatingHours.weekday == weekday)
        )
        existing = existing_q.scalars().all()
        if not is_closed:
            for row in existing:
                try:
                    rs = parse_time_str(row.open_time)
                    re = parse_time_str(row.close_time)
                except Exception:
                    continue
                # overlap if not (new_end <= old_start or new_start >= old_end)
                if not ((e.hour, e.minute) <= (rs.hour, rs.minute) or (s.hour, s.minute) >= (re.hour, re.minute)):
                    raise OperatingHoursServiceError("operating hours overlap with existing entry")

        oh = OperatingHours(
            business_id=business_id,
            weekday=weekday,
            open_time=open_time,
            close_time=close_time,
            is_closed=is_closed,
        )
        db.add(oh)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(oh)
        except IntegrityError as exc:
            await db.rollback()
            logger.exception("db integrity error creating operating hours: %s", exc)
            raise OperatingHoursServiceError("failed creating operating hours") from exc

        return oh

    # -------------------------
    # Read / List
    # -------------------------
    async def list_operating_hours(self, db: AsyncSession, business_id: int) -> List[OperatingHours]:
        q = await db.execute(select(OperatingHours).where(OperatingHours.business_id == business_id).order_by(OperatingHours.weekday, OperatingHours.open_time))
        return q.scalars().all()

    async def get_operating_hour(self, db: AsyncSession, operating_hour_id: int) -> OperatingHours:
        q = await db.execute(select(OperatingHours).where(OperatingHours.id == operating_hour_id))
        oh = q.scalar_one_or_none()
        if not oh:
            raise NotFound("operating hours not found")
        return oh

    # -------------------------
    # Update
    # -------------------------
    async def update_operating_hour(self, db: AsyncSession, operating_hour_id: int, actor_id: Optional[int], data: Dict[str, Any]) -> OperatingHours:
        """
        Update operating hour entry. Re-validate times and overlaps after changes.
        """
        q = await db.execute(select(OperatingHours).where(OperatingHours.id == operating_hour_id))
        oh = q.scalar_one_or_none()
        if not oh:
            raise NotFound("operating hours not found")

        biz_q = await db.execute(select(Business).where(Business.id == oh.business_id))
        biz = biz_q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")

        if not await self._is_owner_or_admin(db, actor_id, biz.owner_id):
            raise Forbidden("not allowed to update operating hours")

        # Apply updates safely
        if "weekday" in data:
            wd = data["weekday"]
            if not isinstance(wd, int) or wd < 0 or wd > 6:
                raise OperatingHoursServiceError("weekday must be 0..6")
            oh.weekday = wd

        if "is_closed" in data:
            oh.is_closed = bool(data["is_closed"])

        if "open_time" in data:
            try:
                _ = parse_time_str(data["open_time"])
                oh.open_time = data["open_time"]
            except Exception:
                raise OperatingHoursServiceError("invalid open_time format")

        if "close_time" in data:
            try:
                _ = parse_time_str(data["close_time"])
                oh.close_time = data["close_time"]
            except Exception:
                raise OperatingHoursServiceError("invalid close_time format")

        # validate ordering if not closed
        if not oh.is_closed:
            try:
                s = parse_time_str(oh.open_time)
                e = parse_time_str(oh.close_time)
            except Exception:
                raise OperatingHoursServiceError("invalid open/close times after update")
            if (e.hour, e.minute) <= (s.hour, s.minute):
                raise OperatingHoursServiceError("close_time must be after open_time")

        # overlap check with sibling rows
        siblings_q = await db.execute(select(OperatingHours).where(OperatingHours.business_id == oh.business_id, OperatingHours.weekday == oh.weekday, OperatingHours.id != oh.id))
        siblings = siblings_q.scalars().all()
        if not oh.is_closed:
            s = parse_time_str(oh.open_time)
            e = parse_time_str(oh.close_time)
            for row in siblings:
                try:
                    rs = parse_time_str(row.open_time)
                    re = parse_time_str(row.close_time)
                except Exception:
                    continue
                if not ((e.hour, e.minute) <= (rs.hour, rs.minute) or (s.hour, s.minute) >= (re.hour, re.minute)):
                    raise OperatingHoursServiceError("update would cause overlap with existing operating hours")

        db.add(oh)
        await db.commit()
        await db.refresh(oh)
        return oh

    # -------------------------
    # Delete
    # -------------------------
    async def delete_operating_hour(self, db: AsyncSession, operating_hour_id: int, actor_id: Optional[int]) -> bool:
        q = await db.execute(select(OperatingHours).where(OperatingHours.id == operating_hour_id))
        oh = q.scalar_one_or_none()
        if not oh:
            raise NotFound("operating hours not found")

        biz_q = await db.execute(select(Business).where(Business.id == oh.business_id))
        biz = biz_q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")

        if not await self._is_owner_or_admin(db, actor_id, biz.owner_id):
            raise Forbidden("not allowed to delete operating hours")

        await db.execute(delete(OperatingHours).where(OperatingHours.id == operating_hour_id))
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
operating_hours_service = OperatingHoursService()
