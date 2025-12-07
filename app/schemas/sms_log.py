from pydantic import BaseModel
from datetime import datetime


class SMSLogOut(BaseModel):
    id: int
    to_number: str
    provider: str
    message: str
    status: str
    response: str
    created_at: datetime

    class Config:
        orm_mode = True
