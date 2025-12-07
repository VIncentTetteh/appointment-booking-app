from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_user
from app.schemas.auth import RegisterIn, LoginIn, TokenOut
from app.models.user import User, RoleEnum
from app.core.security import hash_password, verify_password, create_access_token, create_refresh_token
from sqlalchemy import select

router = APIRouter(prefix="/api/auth", tags=["auth"])

@router.post("/register")
async def register(payload: RegisterIn, db: AsyncSession = Depends(get_db)):
    q = await db.execute(select(User).where(User.email == payload.email))
    exists = q.scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=400, detail="email exists")
    user = User(email=payload.email, phone=payload.phone, hashed_password=hash_password(payload.password), role=RoleEnum.owner)
    db.add(user); await db.flush(); await db.commit(); await db.refresh(user)
    return {"detail":"registered", "user_id": user.id}

@router.post("/login", response_model=TokenOut)
async def login(payload: LoginIn, db: AsyncSession = Depends(get_db)):
    identifier = payload.email or payload.phone
    q = await db.execute(select(User).where((User.email==identifier) | (User.phone==identifier)))
    user = q.scalar_one_or_none()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    access = create_access_token(str(user.id)); refresh = create_refresh_token(str(user.id))
    return TokenOut(access_token=access, expires_in=30)
