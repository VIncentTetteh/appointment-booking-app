# File: app/services/payout_service.py
"""
Payout Service - Production Ready

Responsibilities:
- Business payout requests
- Paystack transfer initiation
- Paystack webhook processing
- Wallet + locked balance accounting
- Admin manual overrides
- Audit logging
"""

from typing import Optional, Dict, Any, List
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select, update, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.payout import Payout, PayoutStatus, PayoutMethod
from app.models.audit_log import AuditLog
from app.models.payment import Payment
from app.utils.exceptions import NotFound, Forbidden, Conflict
from app.core.config import settings
from app.services import paystack_client

import logging

logger = logging.getLogger(__name__)


class PayoutServiceError(Exception):
    pass


class PayoutService:
    # -------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------
    async def _audit(self, db: AsyncSession, user_id: int, action: str, meta: Dict[str, Any]):
        log = AuditLog(
            actor_user_id=user_id,
            action=action,
            meta=meta,
            created_at=datetime.utcnow(),
        )
        db.add(log)
        await db.commit()

    async def _get_business(self, db: AsyncSession, business_id: int) -> Business:
        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")
        return biz

    # -------------------------------------------------------------
    # Create payout request
    # -------------------------------------------------------------
    async def request_payout(
        self,
        db: AsyncSession,
        *,
        business_id: int,
        user_id: int,
        amount: Decimal,
        method: PayoutMethod,
        recipient_code: str,
        reason: Optional[str] = None,
    ) -> Payout:
        if amount <= 0:
            raise Conflict("amount must be positive")

        biz = await self._get_business(db, business_id)

        # must be business owner
        if biz.owner_id != user_id:
            raise Forbidden("you do not own this business")

        # minimum payout amount
        min_amt = Decimal(getattr(settings, "MIN_PAYOUT_AMOUNT", "1"))
        if amount < min_amt:
            raise Conflict(f"minimum payout is {min_amt}")

        # no pending payouts
        stmt = select(Payout).where(Payout.business_id == business_id, Payout.status == PayoutStatus.pending)
        pending = (await db.execute(stmt)).scalars().all()
        if pending:
            raise Conflict("you already have a pending payout request")

        if biz.wallet_balance < amount:
            raise Conflict("insufficient wallet balance")

        # lock funds
        biz.wallet_balance -= amount
        biz.locked_balance += amount
        db.add(biz)
        await db.flush()

        # create payout row
        payout = Payout(
            business_id=business_id,
            amount=amount,
            method=method,
            paystack_recipient=recipient_code,
            reason=reason,
            status=PayoutStatus.pending,
            created_at=datetime.utcnow(),
        )
        db.add(payout)
        await db.flush()

        # call Paystack transfer
        try:
            transfer = await paystack_service.initiate_transfer(
                amount=amount,
                recipient_code=recipient_code,
                reason=reason or f"Payout for business {business_id}"
            )
            payout.paystack_transfer_id = transfer.get("transfer_code")
            payout.paystack_response = transfer
            db.add(payout)
            await db.commit()
        except Exception as e:
            await db.rollback()
            # refund locked funds
            biz.wallet_balance += amount
            biz.locked_balance -= amount
            db.add(biz)
            await db.commit()
            logger.exception("paystack transfer failed")
            raise PayoutServiceError("failed to initiate transfer")

        await self._audit(db, user_id, "request_payout", {"payout_id": payout.id, "amount": str(amount)})
        await db.refresh(payout)
        return payout

    # -------------------------------------------------------------
    #-Handle Paystack transfer webhook
    # -------------------------------------------------------------
    async def process_paystack_webhook(self, db: AsyncSession, data: Dict[str, Any]):
        event = data.get("event")
        payload = data.get("data") or {}

        transfer_code = payload.get("transfer_code") or payload.get("reference")

        if not transfer_code:
            return False

        # find payout by transfer id
        q = await db.execute(select(Payout).where(Payout.paystack_transfer_id == transfer_code))
        payout = q.scalar_one_or_none()
        if not payout:
            return False

        biz = await self._get_business(db, payout.business_id)

        if event == "transfer.success":
            payout.status = PayoutStatus.completed
            biz.locked_balance -= payout.amount
            # funds already deducted from wallet earlier
            db.add(payout)
            db.add(biz)
            await db.commit()

        elif event == "transfer.failed":
            payout.status = PayoutStatus.failed
            # refund
            biz.wallet_balance += payout.amount
            biz.locked_balance -= payout.amount
            db.add(payout)
            db.add(biz)
            await db.commit()

        elif event == "transfer.reversed":
            payout.status = PayoutStatus.reversed
            biz.wallet_balance += payout.amount
            biz.locked_balance -= payout.amount
            db.add(payout)
            db.add(biz)
            await db.commit()

        else:
            return False

        return True

    # -------------------------------------------------------------
    # Admin overrides (manual approve/reject)
    # -------------------------------------------------------------
    async def admin_mark_completed(
        self,
        db: AsyncSession,
        *,
        admin_id: int,
        payout_id: int
    ) -> Payout:

        q = await db.execute(select(Payout).where(Payout.id == payout_id))
        payout = q.scalar_one_or_none()
        if not payout:
            raise NotFound("payout not found")

        biz = await self._get_business(db, payout.business_id)

        if payout.status not in [PayoutStatus.pending, PayoutStatus.failed]:
            raise Conflict("cannot manually complete this payout")

        # complete it
        payout.status = PayoutStatus.completed
        biz.locked_balance -= payout.amount
        db.add(payout)
        db.add(biz)
        await db.commit()

        await self._audit(db, admin_id, "admin_mark_payout_completed", {"payout_id": payout_id})
        return payout

    async def admin_reject_payout(
        self,
        db: AsyncSession,
        *,
        admin_id: int,
        payout_id: int,
        reason: Optional[str] = None
    ) -> Payout:

        q = await db.execute(select(Payout).where(Payout.id == payout_id))
        payout = q.scalar_one_or_none()
        if not payout:
            raise NotFound("payout not found")

        biz = await self._get_business(db, payout.business_id)

        if payout.status != PayoutStatus.pending:
            raise Conflict("only pending payouts can be rejected")

        # refund funds
        biz.wallet_balance += payout.amount
        biz.locked_balance -= payout.amount

        payout.status = PayoutStatus.rejected
        payout.reject_reason = reason

        db.add(biz)
        db.add(payout)
        await db.commit()

        await self._audit(db, admin_id, "admin_reject_payout", {"payout_id": payout_id, "reason": reason})
        return payout

    # -------------------------------------------------------------
    # Views
    # -------------------------------------------------------------
    async def list_payouts(
        self,
        db: AsyncSession,
        *,
        business_id: Optional[int] = None,
        status: Optional[PayoutStatus] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Payout]:

        stmt = select(Payout)
        if business_id:
            stmt = stmt.where(Payout.business_id == business_id)
        if status:
            stmt = stmt.where(Payout.status == status)

        stmt = stmt.order_by(Payout.created_at.desc()).limit(limit).offset(offset)
        q = await db.execute(stmt)
        return q.scalars().all()

    async def get_payout(self, db: AsyncSession, payout_id: int) -> Payout:
        q = await db.execute(select(Payout).where(Payout.id == payout_id))
        payout = q.scalar_one_or_none()
        if not payout:
            raise NotFound("payout not found")
        return payout


# Export singleton
payout_service = PayoutService()
