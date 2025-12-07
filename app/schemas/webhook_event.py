from pydantic import BaseModel
from datetime import datetime


class WebhookEventOut(BaseModel):
    id: int
    provider: str
    event_type: str
    payload: str
    processed: bool
    created_at: datetime

    class Config:
        orm_mode = True
