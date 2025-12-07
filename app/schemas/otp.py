from pydantic import BaseModel
from datetime import datetime


class OTPVerify(BaseModel):
    user_id: int
    code: str


class OTPOut(BaseModel):
    id: int
    user_id: int
    purpose: str
    is_used: bool
    expires_at: datetime

    class Config:
        orm_mode = True
