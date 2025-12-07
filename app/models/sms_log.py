from sqlalchemy import Column, Integer, String, DateTime, func
from app.db.session import Base


class SMSLog(Base):
    __tablename__ = "sms_logs"

    id = Column(Integer, primary_key=True, index=True)
    to_number = Column(String(32), nullable=False)
    provider = Column(String(50))
    message = Column(String, nullable=False)
    status = Column(String(50), nullable=False)
    response = Column(String)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
