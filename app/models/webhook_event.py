from sqlalchemy import Column, Integer, String, Boolean, DateTime, func
from app.db.session import Base


class WebhookEvent(Base):
    __tablename__ = "webhook_events"

    id = Column(Integer, primary_key=True)
    provider = Column(String(50), nullable=False)
    event_type = Column(String(255), nullable=False)
    payload = Column(String)
    processed = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
