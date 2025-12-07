from pydantic import BaseModel
from typing import Optional
from datetime import datetime
from enum import Enum


class BookingStatus(str, Enum):
    pending = "pending"
    confirmed = "confirmed"
    cancelled = "cancelled"
    rescheduled = "rescheduled"
    completed = "completed"
    no_show = "no_show"


class BookingCreate(BaseModel):
    business_id: int
    service_id: int
    staff_id: Optional[int]
    client_name: str
    client_phone: str
    start_at: datetime


class BookingOut(BaseModel):
    id: int
    business_id: int
    service_id: int
    staff_id: Optional[int]
    client_name: str
    client_phone: str
    start_at: datetime
    end_at: datetime
    status: BookingStatus
    price: float

    class Config:
        orm_mode = True
