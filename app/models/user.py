import enum
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Enum, func
from sqlalchemy.orm import relationship
from app.db.session import Base


class RoleEnum(str, enum.Enum):
    admin = "admin"
    owner = "owner"
    staff = "staff"
    client = "client"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=True)
    phone = Column(String(32), index=True, nullable=True)
    full_name = Column(String(255), nullable=True)
    hashed_password = Column(String, nullable=True)
    is_active = Column(Boolean, default=True)
    is_verified = Column(Boolean, default=False)
    role = Column(Enum(RoleEnum), default=RoleEnum.client)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # relationships
    businesses = relationship("Business", back_populates="owner")
    otps = relationship("OTP", back_populates="user", cascade="all, delete-orphan")
    staff_profile = relationship("Staff", back_populates="user", uselist=False)
    bookings = relationship("Booking", back_populates="client")
