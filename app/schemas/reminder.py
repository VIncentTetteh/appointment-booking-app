from pydantic import BaseModel
from datetime import datetime
from enum import Enum
from typing import Optional


class ReminderType(str, Enum):
    booking_confirmation = "booking_confirmation"
    payment_confirmation = "payment_confirmation"
    one_day_before = "one_day_before"
    two_hours_before = "two_hours_before"
    cancelled = "cancelled"
    rescheduled = "rescheduled"
    staff_notification = "staff_notification"


class ReminderChannel(str, Enum):
    sms = "sms"
    whatsapp = "whatsapp"
    email = "email"


class ReminderOut(BaseModel):
    id: int
    booking_id: int
    user_id: Optional[int]
    type: ReminderType
    channel: ReminderChannel
    send_at: datetime
    sent: bool

    class Config:
        orm_mode = True
