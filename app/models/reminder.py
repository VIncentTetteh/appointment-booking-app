import enum
from sqlalchemy import Column, Integer, Enum, DateTime, Boolean, String, ForeignKey, func
from sqlalchemy.orm import relationship
from app.db.session import Base


class ReminderType(str, enum.Enum):
    booking_confirmation = "booking_confirmation"
    payment_confirmation = "payment_confirmation"
    one_day_before = "one_day_before"
    two_hours_before = "two_hours_before"
    cancelled = "cancelled"
    rescheduled = "rescheduled"
    staff_notification = "staff_notification"


class ReminderChannel(str, enum.Enum):
    sms = "sms"
    whatsapp = "whatsapp"
    email = "email"


class Reminder(Base):
    __tablename__ = "reminders"

    id = Column(Integer, primary_key=True)
    booking_id = Column(Integer, ForeignKey("bookings.id", ondelete="CASCADE"))
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    type = Column(Enum(ReminderType), nullable=False)
    channel = Column(Enum(ReminderChannel), nullable=False)
    send_at = Column(DateTime(timezone=True), nullable=False)
    sent = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
