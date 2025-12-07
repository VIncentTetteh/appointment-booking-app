from typing import List, Tuple, Dict
from datetime import date, datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.operating_hours import OperatingHours
from app.models.staff_availability import StaffAvailability
from app.models.booking import Booking, BookingStatus
from app.models.service import Service
from app.models.staff import StaffService, Staff
from app.models.holiday import BusinessHoliday 
from app.utils.time_helpers import time_str_to_dt, TZ, merge_intervals, subtract_intervals, split_intervals_to_slots
import logging
logger = logging.getLogger(__name__)

class AvailabilityService:
    async def get_business_hours_for_date(self, db: AsyncSession, business_id: int, day: date):
        weekday = day.weekday()
        q = await db.execute(select(OperatingHours).where(OperatingHours.business_id == business_id, OperatingHours.weekday == weekday))
        hours = q.scalars().all()
        intervals = []
        for h in hours:
            if h.is_closed: continue
            start = time_str_to_dt(day, h.open_time, TZ); end = time_str_to_dt(day, h.close_time, TZ)
            if end <= start: continue
            intervals.append((start, end))
        return merge_intervals(intervals)

    async def get_staff_ids_for_service(self, db: AsyncSession, business_id: int, service_id: int):
        q = await db.execute(select(StaffService.staff_id).join(Staff, Staff.id == StaffService.staff_id).where(StaffService.service_id == service_id, Staff.business_id == business_id))
        rows = q.scalars().all(); return rows

    async def get_bookings_blockers(self, db: AsyncSession, business_id: int, staff_id: int, day: date):
        day_start = datetime(day.year, day.month, day.day, 0, 0, tzinfo=TZ); day_end = day_start + timedelta(days=1)
        if staff_id:
            q = await db.execute(select(Booking).where(Booking.staff_id == staff_id, Booking.business_id == business_id, Booking.status.in_([BookingStatus.pending, BookingStatus.confirmed, BookingStatus.rescheduled])))
        else:
            q = await db.execute(select(Booking).where(Booking.business_id == business_id, Booking.status.in_([BookingStatus.pending, BookingStatus.confirmed, BookingStatus.rescheduled])))
        bookings = q.scalars().all()
        blockers = []
        for b in bookings:
            if b.end_at <= day_start or b.start_at >= day_end: continue
            s = max(b.start_at, day_start); e = min(b.end_at, day_end); blockers.append((s, e))
        return merge_intervals(blockers)

    async def compute_availability_for_staff(self, db: AsyncSession, business_id: int, service_id: int, staff_id: int, day: date, slot_minutes: int):
        # simplified: business hours considered only
        business_intervals = await self.get_business_hours_for_date(db, business_id, day)
        if not business_intervals: return []
        # staff base: if staff_specific availabilities exist use them; otherwise business hours
        q = await db.execute(select(StaffAvailability).where(StaffAvailability.staff_id == staff_id, StaffAvailability.date == day))
        rows = q.scalars().all()
        staff_base = []
        if rows:
            for r in rows:
                s = time_str_to_dt(day, r.start_time, TZ); e = time_str_to_dt(day, r.end_time, TZ)
                if e > s: staff_base.append((s, e))
        else:
            staff_base = business_intervals.copy()
        # intersect staff_base with business_intervals
        intersects = []
        for s1, e1 in staff_base:
            for s2, e2 in business_intervals:
                s = max(s1, s2); e = min(e1, e2)
                if e > s: intersects.append((s, e))
        intersects = merge_intervals(intersects)
        blockers = await self.get_bookings_blockers(db, business_id, staff_id, day)
        free = subtract_intervals(intersects, blockers)
        slots = split_intervals_to_slots(free, slot_minutes)
        return slots

    async def compute_availability_any_staff(self, db: AsyncSession, business_id: int, service_id: int, day: date, slot_minutes: int):
        staff_ids = await self.get_staff_ids_for_service(db, business_id, service_id)
        per_staff_slots = {}
        for sid in staff_ids:
            slots = await self.compute_availability_for_staff(db, business_id, service_id, sid, day, slot_minutes)
            per_staff_slots[sid] = slots
        slot_map = {}
        for sid, slots in per_staff_slots.items():
            for s, e in slots:
                key = (s.isoformat(), e.isoformat())
                slot_map.setdefault(key, set()).add(sid)
        results = []
        for (s_iso, e_iso), staff_set in sorted(slot_map.items(), key=lambda x: x[0]):
            results.append({"start": s_iso, "end": e_iso, "staff_ids": sorted(list(staff_set))})
        return results

availability_service = AvailabilityService()
