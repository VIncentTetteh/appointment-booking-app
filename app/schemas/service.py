from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class ServiceCreate(BaseModel):
    name: str
    duration_minutes: int
    price: float
    description: Optional[str]
    category: Optional[str]
    online_payment_required: bool = False


class ServiceUpdate(BaseModel):
    name: Optional[str]
    duration_minutes: Optional[int]
    price: Optional[float]
    description: Optional[str]
    category: Optional[str]
    online_payment_required: Optional[bool]


class ServiceOut(BaseModel):
    id: int
    name: str
    category: Optional[str]
    price: float
    duration_minutes: int
    online_payment_required: bool
    created_at: datetime

    class Config:
        orm_mode = True
