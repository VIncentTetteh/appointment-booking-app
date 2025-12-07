from pydantic import BaseModel
from typing import Optional
from datetime import date


class StaffAvailabilityCreate(BaseModel):
    date: Optional[date]
    weekday: Optional[int]
    start_time: str
    end_time: str
    is_blocked: bool = False
    is_recurring: bool = False
    recurrence_end: Optional[date]


class StaffAvailabilityOut(BaseModel):
    id: int
    staff_id: int
    date: Optional[date]
    weekday: Optional[int]
    start_time: str
    end_time: str
    is_blocked: bool
    is_recurring: bool

    class Config:
        orm_mode = True
