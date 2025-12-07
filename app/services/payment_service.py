# File: app/services/payment_service.py
"""
Enhanced Payment Service

- Uses PaystackClient (app.services.paystack_client.paystack_client)
- Provides initialization helper for bookings
- Processes Paystack webhooks (signature verification, persistence, idempotent handling)
- Links payments to bookings and creates Commission rows
"""

from typing import Optional, Dict, Any
from decimal import Decimal, ROUND_DOWN
import json
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.services.paystack_client import paystack_client
from app.models.payment import Payment
from app.models.booking import Booking, BookingStatus
from app.models.commission import Commission
from app.models.webhook_event import WebhookEvent
from app.models.subscription import Subscription
from app.core.config import settings

logger = logging.getLogger(__name__)


class PaymentServiceError(Exception):
    pass


class PaymentService:
    # Initialize a Paystack transaction for a booking
    async def initialize_for_booking(
        self,
        db: AsyncSession,
        booking_id: int,
        email: str,
        amount: float,
        callback_url: Optional[str] = None,
        split_code: Optional[str] = None,
        subaccount: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Initialize Paystack transaction with metadata including booking_id and business_id if available.
        """
        # attach booking & business into metadata if possible
        md = metadata.copy() if metadata else {}
        md.setdefault("booking_id", booking_id)
        # fetch booking to enrich metadata (non-blocking if booking missing)
        try:
            q = await db.execute(select(Booking).where(Booking.id == booking_id))
            booking = q.scalar_one_or_none()
            if booking:
                md.setdefault("business_id", booking.business_id)
                md.setdefault("service_id", booking.service_id)
        except Exception:
            logger.debug("could not load booking metadata for init")

        resp = await paystack_client.initialize_transaction(email=email, amount_gh=amount, reference=None, callback_url=callback_url, metadata=md, split_code=split_code, subaccount=subaccount)
        return resp

    async def verify_transaction(self, reference: str) -> Dict[str, Any]:
        return await paystack_client.verify_transaction(reference)

    # idempotent webhook processing
    async def process_paystack_webhook(self, db: AsyncSession, raw_body: bytes, signature_header: Optional[str]) -> Dict[str, Any]:
        """
        Verify signature, persist webhook event, and handle event types.
        This is intended to be called from the FastAPI webhook endpoint.

        Returns dict with status and notes.
        """
        # verify signature
        try:
            if not paystack_client.verify_webhook_signature(raw_body, signature_header):
                logger.warning("invalid paystack webhook signature")
                return {"ok": False, "reason": "invalid_signature"}
        except Exception as e:
            logger.exception("error verifying signature: %s", e)
            return {"ok": False, "reason": "signature_exception"}

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception as e:
            logger.exception("invalid json payload: %s", e)
            return {"ok": False, "reason": "invalid_json"}

        event_type = payload.get("event") or payload.get("event_type") or payload.get("type")
        data = payload.get("data") or {}

        # persist webhook raw event (idempotent: allow duplicates but mark processed when handled)
        we = WebhookEvent(provider="paystack", event_type=event_type or "unknown", payload=json.dumps(payload), processed=False)
        db.add(we)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(we)
        except Exception:
            # swallow persistence errors but continue handling
            logger.exception("failed saving webhook event record")

        # route event
        try:
            if event_type in ("charge.success", "payment.success", "charge.authenticated"):
                await self._handle_payment_success(db, data)
                return {"ok": True}
            elif event_type in ("charge.failed", "payment.failed"):
                await self._handle_payment_failed(db, data)
                return {"ok": True}
            elif event_type and "subscription" in event_type:
                await self._handle_subscription_event(db, event_type, data)
                return {"ok": True}
            elif event_type in ("transfer.success", "transfer.failed", "transfer.sent"):
                # payouts / transfer events - handle if needed
                await self._handle_transfer_event(db, event_type, data)
                return {"ok": True}
            elif event_type in ("refund.success", "refund.failed"):
                await self._handle_refund_event(db, event_type, data)
                return {"ok": True}
            else:
                logger.info("unhandled paystack event: %s", event_type)
                return {"ok": True, "note": "unhandled_event"}
        except Exception as exc:
            logger.exception("error processing webhook event: %s", exc)
            return {"ok": False, "reason": "processing_error", "error": str(exc)}

    # ---- Handlers ----
    async def _handle_payment_success(self, db: AsyncSession, data: Dict[str, Any]) -> None:
        """
        Idempotently create/update Payment record, mark booking confirmed, create commission.
        """
        # amount is in kobo — convert to major
        raw_amount = data.get("amount", 0)
        amount = (Decimal(raw_amount) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        currency = data.get("currency") or "GHS"
        reference = data.get("reference") or data.get("id") or None
        metadata = data.get("metadata") or {}
        booking_id = metadata.get("booking_id")

        # check existing
        q = await db.execute(select(Payment).where(Payment.provider_reference == reference, Payment.provider == "paystack"))
        existing = q.scalar_one_or_none()
        if existing:
            # already recorded; ensure status updated
            existing.status = "success"
            existing.raw_response = json.dumps(data)
            db.add(existing)
            await db.commit()
            # ensure booking confirmed if linked
            if existing.booking_id:
                await self._confirm_booking_by_id(db, int(existing.booking_id))
            return

        # create payment record
        payment = Payment(
            booking_id=booking_id,
            business_id=metadata.get("business_id"),
            user_id=None,
            amount=amount,
            currency=currency,
            provider="paystack",
            provider_reference=reference,
            status="success",
            raw_response=json.dumps(data),
        )
        db.add(payment)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(payment)
        except Exception as exc:
            await db.rollback()
            logger.exception("failed persisting payment: %s", exc)
            raise PaymentServiceError("failed persisting payment") from exc

        # mark booking confirmed when booking_id present
        if booking_id:
            await self._confirm_booking_by_id(db, int(booking_id))

        # compute and create commission
        try:
            if booking_id:
                await self._create_commission_for_payment(db, int(booking_id), payment, Decimal(settings.COMMISSION_PERCENT))
        except Exception:
            logger.exception("failed creating commission for payment")

    async def _handle_payment_failed(self, db: AsyncSession, data: Dict[str, Any]) -> None:
        raw_amount = data.get("amount", 0)
        amount = (Decimal(raw_amount) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        currency = data.get("currency") or "GHS"
        reference = data.get("reference") or data.get("id") or None
        metadata = data.get("metadata") or {}
        booking_id = metadata.get("booking_id")

        # update existing payment or create failed record
        q = await db.execute(select(Payment).where(Payment.provider_reference == reference, Payment.provider == "paystack"))
        existing = q.scalar_one_or_none()
        if existing:
            existing.status = "failed"
            existing.raw_response = json.dumps(data)
            db.add(existing)
            await db.commit()
            # optionally set booking back to pending
            if existing.booking_id:
                await self._set_booking_status(db, int(existing.booking_id), BookingStatus.pending)
            return

        payment = Payment(
            booking_id=booking_id,
            business_id=metadata.get("business_id"),
            user_id=None,
            amount=amount,
            currency=currency,
            provider="paystack",
            provider_reference=reference,
            status="failed",
            raw_response=json.dumps(data),
        )
        db.add(payment)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(payment)
        except Exception:
            await db.rollback()
            logger.exception("failed persisting failed payment")

        if booking_id:
            await self._set_booking_status(db, int(booking_id), BookingStatus.pending)

    async def _handle_subscription_event(self, db: AsyncSession, event_type: str, data: Dict[str, Any]) -> None:
        """
        Handle subscription created/activated/updated/cancelled/renewed events.
        Keep Subscription table in sync with Paystack.
        """
        # data likely contains subscription object
        sub = data.get("subscription") or data.get("data") or data
        if not sub:
            sub = data
        paystack_sub_id = sub.get("id") or sub.get("subscription_code") or sub.get("subscribed")
        plan = sub.get("plan") or sub.get("plan_code") or None
        customer = sub.get("customer") or sub.get("customer_code") or sub.get("customer_id") or None
        status = sub.get("status") or event_type

        # find existing subscription by paystack id
        if not paystack_sub_id:
            logger.debug("subscription event missing id")
            return

        q = await db.execute(select(Subscription).where(Subscription.paystack_subscription_id == paystack_sub_id))
        existing = q.scalar_one_or_none()
        if existing:
            existing.status = status
            existing.plan_code = plan or existing.plan_code
            existing.current_period_end = sub.get("current_period_end") or existing.current_period_end
            db.add(existing)
            await db.commit()
            return

        # create subscription record if possible (might not have business id mapping)
        # attempt to extract business_id from metadata/customer if present
        business_id = None
        try:
            meta = sub.get("metadata") or {}
            business_id = meta.get("business_id") or None
        except Exception:
            business_id = None

        new_sub = Subscription(business_id=business_id, paystack_subscription_id=paystack_sub_id, plan_code=plan or "", status=status, current_period_end=sub.get("current_period_end"))
        db.add(new_sub)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(new_sub)
        except Exception:
            await db.rollback()
            logger.exception("failed creating subscription record for event")

    async def _handle_transfer_event(self, db: AsyncSession, event_type: str, data: Dict[str, Any]) -> None:
        # placeholder to update Payout/Transfer models if present
        logger.info("transfer event received: %s", event_type)
        # advanced transfer handling omitted — implement per business rules
        return

    async def _handle_refund_event(self, db: AsyncSession, event_type: str, data: Dict[str, Any]) -> None:
        # Update Payment or create refund records
        logger.info("refund event: %s", event_type)

    # ---- helpers ----
    async def _confirm_booking_by_id(self, db: AsyncSession, booking_id: int) -> None:
        q = await db.execute(select(Booking).where(Booking.id == booking_id))
        booking = q.scalar_one_or_none()
        if not booking:
            logger.warning("booking not found to confirm: %s", booking_id)
            return
        # only move to confirmed if not already completed/cancelled
        if booking.status in (BookingStatus.cancelled, BookingStatus.completed):
            logger.info("booking in unconfirmable state %s", booking.status)
            return
        booking.status = BookingStatus.confirmed
        db.add(booking)
        await db.commit()
        await db.refresh(booking)
        logger.info("booking %s marked confirmed by payment webhook", booking_id)

    async def _set_booking_status(self, db: AsyncSession, booking_id: int, status: BookingStatus) -> None:
        q = await db.execute(select(Booking).where(Booking.id == booking_id))
        booking = q.scalar_one_or_none()
        if not booking:
            return
        booking.status = status
        db.add(booking)
        await db.commit()
        await db.refresh(booking)

    async def _create_commission_for_payment(self, db: AsyncSession, booking_id: int, payment: Payment, percent: Decimal) -> Commission:
        """
        Create a Commission row for this payment. Idempotent if Commission exists for payment_id.
        percent is e.g. Decimal("10.0") for 10%
        """
        # check existing commission
        q = await db.execute(select(Commission).where(Commission.payment_id == payment.id))
        existing = q.scalar_one_or_none()
        if existing:
            return existing

        # compute fee
        amt = Decimal(payment.amount)
        pct = Decimal(percent)
        fee = (amt * pct / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)

        commission = Commission(booking_id=booking_id, payment_id=payment.id, amount=amt, percent=pct, fee_amount=fee, paid_out=False)
        db.add(commission)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(commission)
            return commission
        except Exception:
            await db.rollback()
            logger.exception("failed creating commission for payment %s", payment.id)
            raise PaymentServiceError("failed creating commission")

# create singleton
payment_service = PaymentService()
