from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.schemas.business import BusinessCreate, BusinessOut
from app.models.business import Business
from app.api.deps import get_db, get_current_user

router = APIRouter(prefix="/api/business", tags=["business"])

@router.post("/", response_model=BusinessOut)
async def create_business(payload: BusinessCreate, db: AsyncSession = Depends(get_db), current_user=Depends(get_current_user)):
    biz = Business(owner_id=current_user.id, name=payload.name, category=payload.category, address=payload.address, city=payload.city, phone=payload.phone, timezone=payload.timezone)
    db.add(biz); await db.flush(); await db.commit(); await db.refresh(biz)
    return biz
