from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, func
from sqlalchemy.orm import relationship
from app.db.session import Base


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    paystack_subscription_id = Column(String(255), index=True)
    plan_code = Column(String(255))
    status = Column(String(50), default="pending")
    current_period_end = Column(DateTime)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    business = relationship("Business")
