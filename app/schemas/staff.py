from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class StaffCreate(BaseModel):
    display_name: str
    phone: Optional[str]


class StaffUpdate(BaseModel):
    display_name: Optional[str]
    phone: Optional[str]
    is_active: Optional[bool]


class StaffOut(BaseModel):
    id: int
    display_name: str
    phone: Optional[str]
    business_id: int
    is_active: bool
    created_at: datetime

    class Config:
        orm_mode = True
