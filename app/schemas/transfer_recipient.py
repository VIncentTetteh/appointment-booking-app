from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class TransferRecipientOut(BaseModel):
    id: int
    business_id: Optional[int]
    recipient_code: str
    name: Optional[str]
    type: Optional[str]
    details: Optional[dict]
    created_at: datetime

    class Config:
        orm_mode = True
