from sqlalchemy import Column, Integer, String, Numeric, DateTime, ForeignKey, func
from sqlalchemy.orm import relationship
from app.db.session import Base


class Payment(Base):
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True, index=True)
    booking_id = Column(Integer, ForeignKey("bookings.id", ondelete="SET NULL"))
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="SET NULL"))
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    amount = Column(Numeric(10,2), nullable=False)
    currency = Column(String(10), default="GHS")
    provider = Column(String(50))
    provider_reference = Column(String(255), index=True)
    status = Column(String(50), nullable=False)
    raw_response = Column(String)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
