from pydantic import BaseModel
from datetime import date, datetime
from typing import Optional, List

class AvailabilityRequest(BaseModel):
    business_id: int
    service_id: int
    date: date
    staff_id: Optional[int] = None
    slot_minutes: Optional[int] = None

class SlotOut(BaseModel):
    start_at: datetime
    end_at: datetime
    staff_ids: Optional[List[int]] = None
    staff_id: Optional[int] = None
    class Config:
        orm_mode = True
