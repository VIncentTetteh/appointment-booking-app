# ================================
# File: app/models/plan.py
# ================================
from sqlalchemy import Column, Integer, String, Numeric, Enum, DateTime
from sqlalchemy.sql import func
from sqlalchemy.dialects.postgresql import JSONB
from enum import Enum as PyEnum

from app.db.session import Base
from datetime import datetime
from typing import Optional


class BillingCycleEnum(PyEnum):
    monthly = "monthly"
    quarterly = "quarterly"
    yearly = "yearly"


class Plan(Base):
    __tablename__ = "plans"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)
    price = Column(Numeric(10, 2), nullable=False)
    billing_cycle = Column(Enum(BillingCycleEnum), nullable=False)

    # Limits applied to businesses under this plan
    max_staff = Column(Integer, nullable=True)
    max_services = Column(Integer, nullable=True)
    max_monthly_bookings = Column(Integer, nullable=True)
    max_reminders = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Why: keeping __repr__ small helps debugging.
    def __repr__(self) -> str:
        return f"<Plan id={self.id} name={self.name} price={self.price}>"