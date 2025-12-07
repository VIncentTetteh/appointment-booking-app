# File: app/services/staff_availability_service.py
"""
Staff Availability Service

Features:
- Create / update / delete staff availability rows (one-off date or recurring by weekday)
- Blocked periods support (is_blocked)
- Compute effective availability for a staff on a given date:
    - Considers business operating hours, staff availabilities (recurring + date-specific),
      staff blocked periods, public holidays, and existing bookings.
- Produce bookable slots by slot duration (slot_minutes)
- Permission checks: only business owner or admin can modify staff availability

Depends on:
- models: StaffAvailability, Staff, Business, OperatingHours, Holiday, Booking
- utils: time_helpers (parse_time_str, time_str_to_dt, merge_intervals, subtract_intervals, split_intervals_to_slots), timezone TZ
"""

from typing import Optional, List, Tuple, Dict, Any
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import not_, select, and_, or_, delete, func
from sqlalchemy.exc import IntegrityError

from app.models.staff_availability import StaffAvailability
from app.models.staff import Staff
from app.models.business import Business
from app.models.operating_hours import OperatingHours
from app.models.holiday import Holiday
from app.models.booking import Booking, BookingStatus
from app.models.user import User, RoleEnum

from app.utils.time_helpers import (
    parse_time_str,
    time_str_to_dt,
    merge_intervals,
    subtract_intervals,
    split_intervals_to_slots,
    TZ,
)
from app.utils.exceptions import NotFound, Forbidden
from app.core.config import settings

logger = logging.getLogger(__name__)


class StaffAvailabilityServiceError(Exception):
    pass


class StaffAvailabilityService:
    # -------------------------
    # Create / Update / Delete
    # -------------------------
    async def create_availability(
        self,
        db: AsyncSession,
        staff_id: int,
        actor_id: Optional[int],
        *,
        date_value: Optional[date] = None,
        weekday: Optional[int] = None,
        start_time: str,
        end_time: str,
        is_blocked: bool = False,
        is_recurring: bool = False,
        recurrence_end: Optional[date] = None,
    ) -> StaffAvailability:
        """
        Create a staff availability row.
        - date_value: specific date (use with is_recurring=False)
        - weekday: 0..6 for recurring pattern (use with is_recurring=True)
        - is_blocked: whether this is a blocked interval (unavailable)
        - is_recurring: if True, weekday must be set and date_value is ignored (recurrence_end optional)
        - recurrence_end: inclusive last date for recurring rule (optional)
        """
        # verify staff exists and permission (owner/admin by staff)
        q = await db.execute(select(Staff).where(Staff.id == staff_id))
        staff = q.scalar_one_or_none()
        if not staff:
            raise NotFound("staff not found")

        if not await self._is_owner_or_admin_by_staff(db, actor_id, staff_id):
            raise Forbidden("not allowed to manage staff availability")

        # validate times format
        try:
            s_time = parse_time_str(start_time)
            e_time = parse_time_str(end_time)
        except Exception:
            raise StaffAvailabilityServiceError("invalid time format, expected HH:MM")

        if (e_time.hour, e_time.minute) <= (s_time.hour, s_time.minute):
            raise StaffAvailabilityServiceError("end_time must be after start_time")

        # validate recurring vs date
        if is_recurring:
            if weekday is None:
                raise StaffAvailabilityServiceError("weekday required for recurring availability")
            if not isinstance(weekday, int) or not (0 <= weekday <= 6):
                raise StaffAvailabilityServiceError("weekday must be 0..6")
            # recurrence_end if provided must be >= today
            if recurrence_end and recurrence_end < date.today():
                raise StaffAvailabilityServiceError("recurrence_end must be today or future")
        else:
            # one-off date must be provided
            if date_value is None:
                raise StaffAvailabilityServiceError("date is required for one-off availability")

        # Prevent overlapping availability entries for same staff on same date/weekday (conservative)
        # For one-off date: check existing entries with same date_value
        # For recurring: check entries with same weekday (both recurring and one-off on matching weekday dates can collide at runtime, but we check recurring sibling rules)
        if is_recurring:
            siblings_q = await db.execute(
                select(StaffAvailability).where(
                    StaffAvailability.staff_id == staff_id,
                    StaffAvailability.weekday == weekday,
                    StaffAvailability.is_recurring == True,
                )
            )
            siblings = siblings_q.scalars().all()
            for row in siblings:
                try:
                    rs = parse_time_str(row.start_time)
                    re = parse_time_str(row.end_time)
                except Exception:
                    continue
                if not ((e_time.hour, e_time.minute) <= (rs.hour, rs.minute) or (s_time.hour, s_time.minute) >= (re.hour, re.minute)):
                    raise StaffAvailabilityServiceError("recurring availability overlaps existing recurring availability")
        else:
            # one-off date: check same date entries
            existing_q = await db.execute(
                select(StaffAvailability).where(
                    StaffAvailability.staff_id == staff_id,
                    StaffAvailability.date == date_value,
                )
            )
            existing = existing_q.scalars().all()
            for row in existing:
                try:
                    rs = parse_time_str(row.start_time)
                    re = parse_time_str(row.end_time)
                except Exception:
                    continue
                if not ((e_time.hour, e_time.minute) <= (rs.hour, rs.minute) or (s_time.hour, s_time.minute) >= (re.hour, re.minute)):
                    raise StaffAvailabilityServiceError("availability overlaps existing entry for that date")

        av = StaffAvailability(
            staff_id=staff_id,
            date=date_value if not is_recurring else None,
            weekday=(weekday if is_recurring else None),
            start_time=start_time,
            end_time=end_time,
            is_blocked=is_blocked,
            is_recurring=is_recurring,
            recurrence_end=recurrence_end,
        )
        db.add(av)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(av)
        except IntegrityError as exc:
            await db.rollback()
            logger.exception("DB error creating staff availability: %s", exc)
            raise StaffAvailabilityServiceError("failed creating availability") from exc

        return av

    async def update_availability(
        self,
        db: AsyncSession,
        availability_id: int,
        actor_id: Optional[int],
        data: Dict[str, Any],
    ) -> StaffAvailability:
        """
        Update an availability entry. Re-validate times and potential overlaps similarly to create.
        """
        q = await db.execute(select(StaffAvailability).where(StaffAvailability.id == availability_id))
        av = q.scalar_one_or_none()
        if not av:
            raise NotFound("availability not found")

        if not await self._is_owner_or_admin_by_staff(db, actor_id, av.staff_id):
            raise Forbidden("not allowed to update availability")

        # apply changes
        if "start_time" in data:
            try:
                _ = parse_time_str(data["start_time"])
                av.start_time = data["start_time"]
            except Exception:
                raise StaffAvailabilityServiceError("invalid start_time format")
        if "end_time" in data:
            try:
                _ = parse_time_str(data["end_time"])
                av.end_time = data["end_time"]
            except Exception:
                raise StaffAvailabilityServiceError("invalid end_time format")
        if "is_blocked" in data:
            av.is_blocked = bool(data["is_blocked"])
        if "is_recurring" in data:
            av.is_recurring = bool(data["is_recurring"])
        if "weekday" in data:
            wd = data["weekday"]
            if wd is not None and (not isinstance(wd, int) or wd < 0 or wd > 6):
                raise StaffAvailabilityServiceError("weekday must be 0..6")
            av.weekday = wd
        if "date" in data:
            av.date = data["date"]
        if "recurrence_end" in data:
            av.recurrence_end = data["recurrence_end"]

        # basic ordering check
        try:
            s = parse_time_str(av.start_time)
            e = parse_time_str(av.end_time)
        except Exception:
            raise StaffAvailabilityServiceError("invalid start/end times after update")
        if (e.hour, e.minute) <= (s.hour, s.minute):
            raise StaffAvailabilityServiceError("end_time must be after start_time")

        # Overlap checks similar to create (for simplicity here we only check same date or same weekday siblings)
        if av.is_recurring:
            siblings_q = await db.execute(
                select(StaffAvailability).where(
                    StaffAvailability.staff_id == av.staff_id,
                    StaffAvailability.weekday == av.weekday,
                    StaffAvailability.is_recurring == True,
                    StaffAvailability.id != av.id,
                )
            )
            siblings = siblings_q.scalars().all()
            for row in siblings:
                rs = parse_time_str(row.start_time); re = parse_time_str(row.end_time)
                if not ((e.hour, e.minute) <= (rs.hour, rs.minute) or (s.hour, s.minute) >= (re.hour, re.minute)):
                    raise StaffAvailabilityServiceError("update causes overlap with existing recurring availability")
        else:
            siblings_q = await db.execute(
                select(StaffAvailability).where(
                    StaffAvailability.staff_id == av.staff_id,
                    StaffAvailability.date == av.date,
                    StaffAvailability.id != av.id,
                )
            )
            siblings = siblings_q.scalars().all()
            for row in siblings:
                rs = parse_time_str(row.start_time); re = parse_time_str(row.end_time)
                if not ((e.hour, e.minute) <= (rs.hour, rs.minute) or (s.hour, s.minute) >= (re.hour, re.minute)):
                    raise StaffAvailabilityServiceError("update causes overlap with existing availability for date")

        db.add(av)
        await db.commit()
        await db.refresh(av)
        return av

    async def delete_availability(self, db: AsyncSession, availability_id: int, actor_id: Optional[int]) -> bool:
        q = await db.execute(select(StaffAvailability).where(StaffAvailability.id == availability_id))
        av = q.scalar_one_or_none()
        if not av:
            raise NotFound("availability not found")
        if not await self._is_owner_or_admin_by_staff(db, actor_id, av.staff_id):
            raise Forbidden("not allowed to delete availability")
        await db.execute(delete(StaffAvailability).where(StaffAvailability.id == availability_id))
        await db.commit()
        return True

    async def list_availabilities_for_staff(self, db: AsyncSession, staff_id: int, from_date: Optional[date] = None, to_date: Optional[date] = None) -> List[StaffAvailability]:
        """
        Return availability rows for a staff. If from_date/to_date provided, include recurring rules that could apply in range.
        Note: recurring rows remain as rows; caller responsible for expanding recurring to actual dates if needed (use get_effective_staff_intervals_for_date)
        """
        stmt = select(StaffAvailability).where(StaffAvailability.staff_id == staff_id)
        if from_date:
            # include entries whose date >= from_date OR recurring ones whose recurrence_end >= from_date or recurrence_end is null
            stmt = stmt.where(
                or_(
                    StaffAvailability.date >= from_date,
                    and_(StaffAvailability.is_recurring == True, or_(StaffAvailability.recurrence_end == None, StaffAvailability.recurrence_end >= from_date)),
                )
            )
        if to_date:
            stmt = stmt.where(
                or_(
                    StaffAvailability.date <= to_date,
                    and_(StaffAvailability.is_recurring == True, or_(StaffAvailability.recurrence_end == None, StaffAvailability.recurrence_end <= to_date)),
                )
            )
        rs = await db.execute(stmt.order_by(StaffAvailability.date, StaffAvailability.weekday, StaffAvailability.start_time))
        return rs.scalars().all()

    # -------------------------
    # Compute effective intervals & slots for a date
    # -------------------------
    async def get_effective_staff_intervals_for_date(
        self,
        db: AsyncSession,
        business_id: int,
        staff_id: int,
        day: date,
        *,
        consider_business_hours: bool = True,
        consider_holidays: bool = True,
    ) -> List[Tuple[datetime, datetime]]:
        """
        Compute the list of available (free) datetime intervals for a staff on a given date.
        Steps:
          1. Get business operating intervals for the weekday.
          2. Get staff availability intervals for that date: include date-specific rows matching date and recurring rows matching weekday and recurrence_end.
          3. Merge staff intervals with business intervals (intersection).
          4. Get blocked intervals (staff.availabilities with is_blocked True that apply to that date).
          5. Get booking blockers (pending/confirmed/rescheduled).
          6. Subtract blocked intervals and booking blockers from the merged intervals.
        Returns list of (start_dt, end_dt) in TZ timezone.
        """
        # get business hours intervals for the day
        business_intervals: List[Tuple[datetime, datetime]] = []
        if consider_business_hours:
            wd = day.weekday()
            q = await db.execute(select(OperatingHours).where(OperatingHours.business_id == business_id, OperatingHours.weekday == wd))
            hours = q.scalars().all()
            for h in hours:
                if h.is_closed:
                    continue
                try:
                    sdt = time_str_to_dt(day, h.open_time, TZ)
                    edt = time_str_to_dt(day, h.close_time, TZ)
                except Exception:
                    continue
                if edt > sdt:
                    business_intervals.append((sdt, edt))
        else:
            # fallback full day
            business_intervals.append((time_str_to_dt(day, "00:00", TZ), time_str_to_dt(day, "23:59", TZ)))

        business_intervals = merge_intervals(business_intervals)
        if not business_intervals:
            return []

        # get staff availability rows that apply to this date
        wd = day.weekday()
        # date-specific rows
        q_date = await db.execute(
            select(StaffAvailability).where(
                StaffAvailability.staff_id == staff_id,
                StaffAvailability.date == day,
            )
        )
        date_rows = q_date.scalars().all()
        # recurring rows that match weekday and either no recurrence_end or recurrence_end >= day
        q_recur = await db.execute(
            select(StaffAvailability).where(
                StaffAvailability.staff_id == staff_id,
                StaffAvailability.is_recurring == True,
                StaffAvailability.weekday == wd,
                or_(StaffAvailability.recurrence_end == None, StaffAvailability.recurrence_end >= day),
            )
        )
        recur_rows = q_recur.scalars().all()

        # assemble staff base intervals (only non-blocked availabilities considered as providing available time)
        staff_base_intervals: List[Tuple[datetime, datetime]] = []
        for r in date_rows + recur_rows:
            if r.is_blocked:
                continue
            try:
                sdt = time_str_to_dt(day, r.start_time, TZ)
                edt = time_str_to_dt(day, r.end_time, TZ)
            except Exception:
                continue
            if edt > sdt:
                staff_base_intervals.append((sdt, edt))

        # if staff_base_intervals empty -> assume staff uses business hours as base (available whole business hours)
        if not staff_base_intervals:
            staff_base_intervals = business_intervals.copy()

        staff_base_intervals = merge_intervals(staff_base_intervals)

        # intersect staff_base_intervals with business_intervals
        intersects: List[Tuple[datetime, datetime]] = []
        for s1, e1 in staff_base_intervals:
            for s2, e2 in business_intervals:
                s = max(s1, s2)
                e = min(e1, e2)
                if e > s:
                    intersects.append((s, e))
        intersects = merge_intervals(intersects)

        # gather blockers: blocked availability rows (date-specific and recurring blocks) + bookings + business holidays
        blockers: List[Tuple[datetime, datetime]] = []

        # blocked availability rows
        q_block_date = await db.execute(
            select(StaffAvailability).where(
                StaffAvailability.staff_id == staff_id,
                StaffAvailability.date == day,
                StaffAvailability.is_blocked == True,
            )
        )
        q_block_recur = await db.execute(
            select(StaffAvailability).where(
                StaffAvailability.staff_id == staff_id,
                StaffAvailability.is_recurring == True,
                StaffAvailability.weekday == wd,
                StaffAvailability.is_blocked == True,
                or_(StaffAvailability.recurrence_end == None, StaffAvailability.recurrence_end >= day),
            )
        )
        block_rows = q_block_date.scalars().all() + q_block_recur.scalars().all()
        for b in block_rows:
            try:
                bs = time_str_to_dt(day, b.start_time, TZ)
                be = time_str_to_dt(day, b.end_time, TZ)
            except Exception:
                continue
            if be > bs:
                blockers.append((bs, be))

        # bookings blockers (pending/confirmed/rescheduled)
        active_statuses = [BookingStatus.pending.value, BookingStatus.confirmed.value, BookingStatus.rescheduled.value]
        day_start = datetime(day.year, day.month, day.day, 0, 0, tzinfo=TZ)
        day_end = day_start + timedelta(days=1)
        q_bookings = await db.execute(
            select(Booking).where(
                Booking.staff_id == staff_id,
                Booking.business_id == business_id,
                Booking.status.in_(active_statuses),
                not_( or_(Booking.end_at <= day_start, Booking.start_at >= day_end) )
            )
        )
        # Note: SQLAlchemy lacks 'not_' imported above; import here. But to avoid import complexity, fetch bookings broadly and filter in Python:
        q_bookings = await db.execute(
            select(Booking).where(
                Booking.staff_id == staff_id,
                Booking.business_id == business_id,
                Booking.status.in_(active_statuses),
            )
        )
        bookings = q_bookings.scalars().all()
        for b in bookings:
            # only consider bookings that intersect this date
            if b.end_at <= day_start or b.start_at >= day_end:
                continue
            s = max(b.start_at, day_start)
            e = min(b.end_at, day_end)
            blockers.append((s, e))

        # business holidays (if consider_holidays True) -> block full business hours for that date
        if consider_holidays:
            q_h = await db.execute(select(Holiday).where(Holiday.business_id == business_id, Holiday.date == day))
            hol = q_h.scalar_one_or_none()
            if hol:
                # block entire business intervals (or full day)
                for s, e in business_intervals:
                    blockers.append((s, e))

        # merge blockers and subtract from intersects
        merged_blockers = merge_intervals(blockers)
        free_intervals = subtract_intervals(intersects, merged_blockers)
        free_intervals = merge_intervals(free_intervals)
        return free_intervals

    async def get_slots_for_date(
        self,
        db: AsyncSession,
        business_id: int,
        staff_id: int,
        day: date,
        slot_minutes: int = 30,
        *,
        consider_business_hours: bool = True,
        consider_holidays: bool = True,
    ) -> List[Tuple[datetime, datetime]]:
        """
        Return list of available slots (start_dt, end_dt) for staff on that date using slot_minutes.
        """
        intervals = await self.get_effective_staff_intervals_for_date(db, business_id, staff_id, day, consider_business_hours=consider_business_hours, consider_holidays=consider_holidays)
        slots = split_intervals_to_slots(intervals, slot_minutes)
        return slots

    # -------------------------
    # Block period convenience
    # -------------------------
    async def block_period(
        self,
        db: AsyncSession,
        staff_id: int,
        actor_id: Optional[int],
        *,
        date_value: Optional[date] = None,
        weekday: Optional[int] = None,
        start_time: str,
        end_time: str,
        is_recurring: bool = False,
        recurrence_end: Optional[date] = None,
    ) -> StaffAvailability:
        """
        Convenience to create a blocked availability entry.
        """
        return await self.create_availability(
            db,
            staff_id,
            actor_id,
            date_value=date_value,
            weekday=weekday,
            start_time=start_time,
            end_time=end_time,
            is_blocked=True,
            is_recurring=is_recurring,
            recurrence_end=recurrence_end,
        )

    # -------------------------
    # Permission helpers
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

    async def _is_owner_or_admin_by_staff(self, db: AsyncSession, user_id: Optional[int], staff_id: int) -> bool:
        q = await db.execute(select(Staff).where(Staff.id == staff_id))
        s = q.scalar_one_or_none()
        if not s:
            return False
        return await self._is_owner_of_business(db, user_id, s.business_id) or await self._is_admin(db, user_id)


# exported singleton
staff_availability_service = StaffAvailabilityService()
