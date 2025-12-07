from fastapi import APIRouter, Request, Header, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_db
from app.services.paystack_client import paystack_client
from app.services.payment_service import payment_service
import logging

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/payments", tags=["payments"])

@router.post("/initialize")
async def initialize_payment(email: str, amount: float, callback_url: str = None, split_code: str = None, subaccount: str = None):
    resp = await paystack_client.initialize_transaction(email=email, amount_gh=amount, callback_url=callback_url, split_code=split_code, subaccount=subaccount)
    return resp

@router.get("/verify/{reference}")
async def verify_payment(reference: str, db: AsyncSession = Depends(get_db)):
    resp = await paystack_client.verify_transaction(reference)
    # basic persistence omitted here
    return resp

@router.post("/webhook")
async def paystack_webhook(request: Request, x_paystack_signature: str = Header(None), db: AsyncSession = Depends(get_db)):
    body = await request.body()
    if not paystack_client.verify_webhook_signature(body, x_paystack_signature):
        logger.warning("Invalid signature")
        raise HTTPException(status_code=400, detail="invalid signature")
    payload = await request.json()
    await payment_service.process_paystack_event(db, payload)
    return {"status": True}
