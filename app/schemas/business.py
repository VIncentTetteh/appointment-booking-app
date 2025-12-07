from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class BusinessCreate(BaseModel):
    name: str
    category: Optional[str]
    address: Optional[str]
    city: Optional[str]
    phone: Optional[str]
    timezone: Optional[str] = "Africa/Accra"


class BusinessUpdate(BaseModel):
    name: Optional[str]
    category: Optional[str]
    address: Optional[str]
    city: Optional[str]
    phone: Optional[str]
    timezone: Optional[str]


class BusinessOut(BaseModel):
    id: int
    name: str
    category: Optional[str]
    address: Optional[str]
    city: Optional[str]
    phone: Optional[str]
    timezone: str
    created_at: datetime

    class Config:
        orm_mode = True
