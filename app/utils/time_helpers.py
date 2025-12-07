from datetime import datetime, time, timedelta, date
from zoneinfo import ZoneInfo
from typing import List, Tuple

TZ = ZoneInfo("Africa/Accra")


def parse_time_str(t: str) -> time:
    # critical: ensures HH:MM format is respected
    h, m = map(int, t.split(":"))
    return time(hour=h, minute=m)


def time_str_to_dt(d: date, t: str, tz: ZoneInfo = TZ) -> datetime:
    tt = parse_time_str(t)
    return datetime(d.year, d.month, d.day, tt.hour, tt.minute, tzinfo=tz)


def merge_intervals(intervals: List[Tuple[datetime, datetime]]):
    if not intervals:
        return []
    intervals = sorted(intervals, key=lambda x: x[0])
    merged = []
    cur_start, cur_end = intervals[0]

    for start, end in intervals[1:]:
        if start <= cur_end:
            cur_end = max(cur_end, end)
        else:
            merged.append((cur_start, cur_end))
            cur_start, cur_end = start, end

    merged.append((cur_start, cur_end))
    return merged


def subtract_intervals(base, blocks):
    if not base:
        return []
    if not blocks:
        return base

    blocks = merge_intervals(blocks)
    result = []

    for b_start, b_end in base:
        cur = b_start
        for s, e in blocks:
            if e <= cur:
                continue
            if s >= b_end:
                break
            if s > cur:
                result.append((cur, min(s, b_end)))
            cur = max(cur, e)
            if cur >= b_end:
                break
        if cur < b_end:
            result.append((cur, b_end))
    return result


def split_intervals_to_slots(intervals, slot_minutes):
    slots = []
    delta = timedelta(minutes=slot_minutes)
    for start, end in intervals:
        cur = start
        while cur + delta <= end:
            slots.append((cur, cur + delta))
            cur += delta
    return slots
