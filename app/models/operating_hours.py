from sqlalchemy import Column, Integer, String, Boolean, ForeignKey
from sqlalchemy.orm import relationship
from app.db.session import Base


class OperatingHours(Base):
    __tablename__ = "operating_hours"

    id = Column(Integer, primary_key=True, index=True)
    business_id = Column(Integer, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
    weekday = Column(Integer, nullable=False)  # 0=Mon
    open_time = Column(String(10), nullable=False)
    close_time = Column(String(10), nullable=False)
    is_closed = Column(Boolean, default=False)

    business = relationship("Business", back_populates="operating_hours")
