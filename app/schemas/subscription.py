from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class SubscriptionCreate(BaseModel):
    plan_code: str


class SubscriptionOut(BaseModel):
    id: int
    business_id: int
    plan_code: str
    paystack_subscription_id: Optional[str]
    status: str
    current_period_end: Optional[datetime]

    class Config:
        orm_mode = True
