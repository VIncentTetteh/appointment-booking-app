from pydantic import BaseModel
from datetime import datetime


class CommissionOut(BaseModel):
    id: int
    booking_id: int
    payment_id: int
    amount: float
    percent: float
    fee_amount: float
    paid_out: bool
    created_at: datetime

    class Config:
        orm_mode = True
