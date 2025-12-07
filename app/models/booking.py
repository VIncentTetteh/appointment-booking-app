import enum
from sqlalchemy import Column, Integer, DateTime, String, ForeignKey, Numeric, Enum, func
from sqlalchemy.orm import relationship
from app.db.session import Base


class BookingStatus(str, enum.Enum):
    pending = "pending"
    confirmed = "confirmed"
    cancelled = "cancelled"
    rescheduled = "rescheduled"
    completed = "completed"
    no_show = "no_show"


class Booking(Base):
    __tablename__ = "bookings"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    staff_id = Column(Integer, ForeignKey("staff.id", ondelete="SET NULL"))
    service_id = Column(Integer, ForeignKey("services.id", ondelete="SET NULL"), nullable=False)
    client_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    client_name = Column(String(255), nullable=False)
    client_phone = Column(String(32), nullable=False)
    start_at = Column(DateTime(timezone=True), nullable=False, index=True)
    end_at = Column(DateTime(timezone=True), nullable=False)
    status = Column(Enum(BookingStatus), default=BookingStatus.pending)
    price = Column(Numeric(10,2), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    staff = relationship("Staff", back_populates="bookings")
    client = relationship("User", back_populates="bookings")
