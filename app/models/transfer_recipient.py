from sqlalchemy import Column, Integer, String, JSON, DateTime, ForeignKey, func
from sqlalchemy.orm import relationship
from app.db.session import Base


class TransferRecipient(Base):
    __tablename__ = "transfer_recipients"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"))
    recipient_code = Column(String(255), unique=True, index=True)
    name = Column(String(255))
    type = Column(String(50))
    details = Column(JSON)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    business = relationship("Business")
