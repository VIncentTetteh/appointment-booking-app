from pydantic import BaseModel
from datetime import date


class HolidayCreate(BaseModel):
    date: date


class HolidayOut(BaseModel):
    id: int
    date: date

    class Config:
        orm_mode = True
