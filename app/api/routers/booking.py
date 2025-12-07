from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db, get_current_user
from app.schemas.booking import BookingCreate, BookingOut
from app.services.booking_service import booking_service, BookingConflictError

router = APIRouter(prefix="/api/booking", tags=["booking"])

@router.post("/", response_model=BookingOut, status_code=201)
async def create_booking(payload: BookingCreate, db: AsyncSession = Depends(get_db), current_user=Depends(get_current_user)):
    if payload.start_at.tzinfo is None:
        raise HTTPException(status_code=400, detail="start_at must be timezone-aware")
    payload_dict = payload.dict()
    try:
        booking = await booking_service.create_booking_atomic(db, payload_dict, actor_user_id=current_user.id)
    except BookingConflictError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return booking
