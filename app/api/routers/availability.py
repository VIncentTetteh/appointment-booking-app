from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_user
from app.schemas.availability import AvailabilityRequest, SlotOut
from app.services.availability_service import availability_service
from app.models.service import Service
from sqlalchemy import select
from datetime import datetime
from typing import List

router = APIRouter(prefix="/api/availability", tags=["availability"])

@router.post("/slots", response_model=List[SlotOut])
async def get_slots(req: AvailabilityRequest, db: AsyncSession = Depends(get_db), current_user=Depends(get_current_user)):
    q = await db.execute(select(Service).where(Service.id == req.service_id))
    svc = q.scalar_one_or_none()
    if not svc:
        raise HTTPException(status_code=404, detail="service not found")
    slot_minutes = req.slot_minutes or int(svc.duration_minutes)
    if req.staff_id:
        slots = await availability_service.compute_availability_for_staff(db, req.business_id, req.service_id, req.staff_id, req.date, slot_minutes)
        out = [{"start_at": s, "end_at": e, "staff_id": req.staff_id} for s, e in slots]
        return out
    raw = await availability_service.compute_availability_any_staff(db, req.business_id, req.service_id, req.date, slot_minutes)
    out = []
    for r in raw:
        s = datetime.fromisoformat(r["start"]); e = datetime.fromisoformat(r["end"])
        out.append({"start_at": s, "end_at": e, "staff_ids": r["staff_ids"]})
    return out
