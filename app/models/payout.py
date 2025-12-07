from sqlalchemy import Column, Integer, String, Numeric, Boolean, JSON, DateTime, ForeignKey, func
from sqlalchemy.orm import relationship
from app.db.session import Base


class Payout(Base):
    __tablename__ = "payouts"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="SET NULL"))
    recipient_code = Column(String(255), index=True)
    amount = Column(Numeric(12,2), nullable=False)
    currency = Column(String(10), default="NGN")
    provider = Column(String(50), default="paystack")
    provider_reference = Column(String(255), index=True)
    status = Column(String(50), default="pending")
    raw_response = Column(JSON)
    paid_out = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    business = relationship("Business")
