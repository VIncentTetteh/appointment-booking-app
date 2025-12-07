from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class PaymentOut(BaseModel):
    id: int
    booking_id: Optional[int]
    amount: float
    currency: str
    provider: Optional[str]
    provider_reference: Optional[str]
    status: str
    created_at: datetime

    class Config:
        orm_mode = True
