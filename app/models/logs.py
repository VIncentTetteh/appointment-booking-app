from sqlalchemy import Column, Integer, String, JSON, DateTime, func, Boolean
from app.db.session import Base

class SMSLog(Base):
    __tablename__ = "sms_logs"
    id = Column(Integer, primary_key=True, index=True)
    to_number = Column(String(32), nullable=False)
    provider = Column(String(50))
    message = Column(String, nullable=False)
    status = Column(String(50), nullable=False)
    response = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    id = Column(Integer, primary_key=True, index=True)
    provider = Column(String(50), nullable=False)
    event_type = Column(String(255), nullable=False)
    payload = Column(String, nullable=True)
    processed = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
