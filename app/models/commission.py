from sqlalchemy import Column, Integer, Numeric, DateTime, ForeignKey, Boolean, func
from app.db.session import Base


class Commission(Base):
    __tablename__ = "commissions"

    id = Column(Integer, primary_key=True, index=True)
    booking_id = Column(Integer, ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False)
    payment_id = Column(Integer, ForeignKey("payments.id", ondelete="SET NULL"))
    payout_id = Column(Integer)
    amount = Column(Numeric(10,2), nullable=False)
    percent = Column(Numeric(5,2), nullable=False)
    fee_amount = Column(Numeric(10,2), nullable=False)
    paid_out = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
