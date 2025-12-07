# File: app/services/commission_service.py
"""
Commission Service - production-ready

Responsibilities:
- Compute commission (fee) for payments/bookings
- Create idempotent Commission rows from payments
- Query unpaid commissions (per business or globally)
- Aggregate commissions for reporting
- Batch unpaid commissions into a Payout record and mark commissions as paid/pending payout
- Mark commissions as paid (after successful payout)
"""

from typing import Optional, List, Tuple, Dict, Any
from decimal import Decimal, ROUND_DOWN, getcontext
from datetime import datetime, date
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func, and_, delete
from sqlalchemy.exc import IntegrityError

from app.models.commission import Commission
from app.models.payment import Payment
from app.models.booking import Booking
from app.models.payout import Payout
from app.models.business import Business
from app.core.config import settings

# set decimal precision adequate for money operations
getcontext().prec = 28

logger = logging.getLogger(__name__)


class CommissionServiceError(Exception):
    pass


class CommissionService:
    DEFAULT_PERCENT = Decimal(str(getattr(settings, "COMMISSION_PERCENT", "10.0")))  # percent as string e.g. "10.0"

    def _to_decimal(self, v: Any) -> Decimal:
        if isinstance(v, Decimal):
            return v
        return Decimal(str(v))

    def compute_commission_amount(self, amount: Decimal, percent: Optional[Decimal] = None) -> Decimal:
        """
        Compute commission fee amount for given gross amount and percent.
        Returns fee rounded to 2 decimal places (ROUND_DOWN).
        """
        pct = self._to_decimal(percent) if percent is not None else self.DEFAULT_PERCENT
        amt = self._to_decimal(amount)
        fee = (amt * pct / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        return fee

    async def create_commission_for_payment(
        self,
        db: AsyncSession,
        booking_id: int,
        payment_id: int,
        percent: Optional[Decimal] = None,
    ) -> Commission:
        """
        Create a Commission row for a completed payment. Idempotent by payment_id.
        - booking_id: associated booking
        - payment_id: associated payment record id
        - percent: optional override percent (Decimal)
        Returns Commission instance.
        """
        # check existing by payment_id
        q = await db.execute(select(Commission).where(Commission.payment_id == payment_id))
        existing = q.scalar_one_or_none()
        if existing:
            return existing

        # load payment
        q2 = await db.execute(select(Payment).where(Payment.id == payment_id))
        payment = q2.scalar_one_or_none()
        if not payment:
            raise CommissionServiceError("payment not found")

        gross = self._to_decimal(payment.amount)
        pct = self._to_decimal(percent) if percent is not None else self.DEFAULT_PERCENT
        fee_amount = self.compute_commission_amount(gross, pct)

        # amount column in Commission is often the gross amount (or can be the commission amount).
        # We'll store 'amount' as gross (full payment) and 'fee_amount' as platform commission
        commission = Commission(
            booking_id=booking_id,
            payment_id=payment_id,
            payout_id=None,
            amount=gross,
            percent=pct,
            fee_amount=fee_amount,
            paid_out=False,
        )
        db.add(commission)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(commission)
            return commission
        except IntegrityError:
            await db.rollback()
            # concurrent insertion; attempt to fetch existing again
            q3 = await db.execute(select(Commission).where(Commission.payment_id == payment_id))
            existing2 = q3.scalar_one_or_none()
            if existing2:
                return existing2
            raise CommissionServiceError("failed creating commission")

    async def get_unpaid_commissions(self, db: AsyncSession, business_id: Optional[int] = None, limit: Optional[int] = None) -> List[Commission]:
        """
        Return unpaid Commission rows optionally filtered by business_id.
        """
        stmt = select(Commission).where(Commission.paid_out == False)
        if business_id is not None:
            # need to join payment -> business or booking -> business; the commission model includes booking_id but not business_id directly
            # we will join Payment if available
            stmt = stmt.join(Payment, Commission.payment_id == Payment.id).where(Payment.business_id == business_id)
        stmt = stmt.order_by(Commission.created_at)
        if limit:
            stmt = stmt.limit(limit)
        rs = await db.execute(stmt)
        return rs.scalars().all()

    async def aggregate_commissions(self, db: AsyncSession, from_date: Optional[date] = None, to_date: Optional[date] = None, business_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Aggregate commission totals and counts for reporting.
        Returns dict: {total_gross, total_fee, total_commissions_count}
        """
        stmt = select(func.coalesce(func.sum(Commission.amount), 0), func.coalesce(func.sum(Commission.fee_amount), 0), func.count(Commission.id))
        conds = []
        if from_date:
            conds.append(Commission.created_at >= datetime(from_date.year, from_date.month, from_date.day))
        if to_date:
            conds.append(Commission.created_at <= datetime(to_date.year, to_date.month, to_date.day, 23, 59, 59))
        if business_id is not None:
            # join via Payment to filter business
            stmt = stmt.select_from(Commission).join(Payment, Commission.payment_id == Payment.id).where(*conds, Payment.business_id == business_id)
        else:
            stmt = stmt.select_from(Commission).where(*conds)
        q = await db.execute(stmt)
        total_gross, total_fee, count = q.fetchone()
        return {"total_gross": Decimal(total_gross or 0).quantize(Decimal("0.01")), "total_fee": Decimal(total_fee or 0).quantize(Decimal("0.01")), "count": int(count or 0)}

    async def mark_commissions_paid(self, db: AsyncSession, commission_ids: List[int], payout_id: Optional[int] = None) -> List[Commission]:
        """
        Atomically mark provided commissions as paid (paid_out=True) and attach optional payout_id.
        Returns list of updated Commission objects.
        """
        if not commission_ids:
            return []

        # Use update + returning pattern; SQLAlchemy async supports fetch after commit by querying again
        await db.execute(
            update(Commission)
            .where(Commission.id.in_(commission_ids))
            .values(paid_out=True, payout_id=payout_id)
        )
        await db.commit()
        # fetch updated rows
        q = await db.execute(select(Commission).where(Commission.id.in_(commission_ids)))
        return q.scalars().all()

    async def create_payout_from_unpaid_commissions(self, db: AsyncSession, business_id: int, min_total: Optional[Decimal] = None) -> Tuple[Payout, List[Commission]]:
        """
        Batch unpaid commissions for a business into a single Payout record and mark those commissions with payout_id.
        - min_total: optional minimum sum required to create payout (Decimal).
        Returns (payout, commissions_included)
        NOTE: This function only creates a Payout record in DB. The actual transfer to provider should be performed by payout_service.
        """
        # gather unpaid commissions for business
        stmt = (
            select(Commission)
            .join(Payment, Commission.payment_id == Payment.id)
            .where(Payment.business_id == business_id, Commission.paid_out == False)
            .order_by(Commission.created_at)
        )
        rs = await db.execute(stmt)
        commissions = rs.scalars().all()
        if not commissions:
            raise CommissionServiceError("no unpaid commissions for business")

        total_fee = sum((self._to_decimal(c.fee_amount) for c in commissions), Decimal("0.00"))
        total_fee = total_fee.quantize(Decimal("0.01"), rounding=ROUND_DOWN)

        if min_total and total_fee < self._to_decimal(min_total):
            raise CommissionServiceError(f"payout total {total_fee} below minimum {min_total}")

        # Create Payout record
        payout = Payout(
            business_id=business_id,
            recipient_code=None,  # fill by payout service when creating transfer recipient
            amount=total_fee,
            currency=getattr(settings, "PAYOUT_CURRENCY", "GHS"),
            provider="paystack",
            provider_reference=None,
            status="pending",
            raw_response=None,
            paid_out=False,
        )
        db.add(payout)
        try:
            await db.flush()
            # mark commissions with payout_id (atomic-ish within same transaction)
            comp_ids = [int(c.id) for c in commissions]
            await db.execute(update(Commission).where(Commission.id.in_(comp_ids)).values(payout_id=payout.id))
            await db.commit()
            await db.refresh(payout)
        except IntegrityError:
            await db.rollback()
            raise CommissionServiceError("failed creating payout batch")

        # re-fetch commissions to reflect updated payout_id
        q2 = await db.execute(select(Commission).where(Commission.payout_id == payout.id))
        updated_comms = q2.scalars().all()
        return payout, updated_comms

    async def mark_payout_completed(self, db: AsyncSession, payout_id: int, provider_reference: Optional[str] = None) -> Payout:
        """
        Mark payout as completed (paid_out=True) and mark included commissions as paid_out=True.
        Returns updated Payout.
        """
        q = await db.execute(select(Payout).where(Payout.id == payout_id))
        payout = q.scalar_one_or_none()
        if not payout:
            raise CommissionServiceError("payout not found")

        payout.provider_reference = provider_reference
        payout.status = "completed"
        payout.paid_out = True
        db.add(payout)

        # mark related commissions paid
        await db.execute(update(Commission).where(Commission.payout_id == payout.id).values(paid_out=True))
        await db.commit()
        await db.refresh(payout)
        return payout

    # Utility: list commissions for business (with filters)
    async def list_commissions(
        self,
        db: AsyncSession,
        business_id: Optional[int] = None,
        paid_out: Optional[bool] = None,
        limit: Optional[int] = 100,
        offset: Optional[int] = 0,
    ) -> Tuple[List[Commission], int]:
        stmt = select(Commission)
        if business_id is not None:
            stmt = stmt.join(Payment, Commission.payment_id == Payment.id).where(Payment.business_id == business_id)
        if paid_out is not None:
            stmt = stmt.where(Commission.paid_out == paid_out)
        total_q = await db.execute(select(func.count()).select_from(stmt.subquery()))
        total = int(total_q.scalar_one())
        stmt = stmt.offset(offset).limit(limit).order_by(Commission.created_at.desc())
        rs = await db.execute(stmt)
        return rs.scalars().all(), total


# singleton instance
commission_service = CommissionService()
