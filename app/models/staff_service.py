from sqlalchemy import Column, Integer, ForeignKey, UniqueConstraint
from sqlalchemy.orm import relationship
from app.db.session import Base


class StaffService(Base):
    __tablename__ = "staff_services"

    id = Column(Integer, primary_key=True, index=True)
    staff_id = Column(Integer, ForeignKey("staff.id", ondelete="CASCADE"), nullable=False)
    service_id = Column(Integer, ForeignKey("services.id", ondelete="CASCADE"), nullable=False)

    __table_args__ = (UniqueConstraint("staff_id", "service_id", name="uq_staff_service"),)

    staff = relationship("Staff", back_populates="services")
