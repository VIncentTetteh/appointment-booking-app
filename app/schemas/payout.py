from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class PayoutOut(BaseModel):
    id: int
    business_id: Optional[int]
    recipient_code: Optional[str]
    amount: float
    currency: str
    provider: str
    provider_reference: Optional[str]
    status: str
    paid_out: bool
    created_at: datetime

    class Config:
        orm_mode = True
