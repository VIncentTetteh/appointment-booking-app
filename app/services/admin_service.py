# File: app/services/admin_service.py
"""
Admin Service - FULL PRODUCTION VERSION

Responsibilities:
- Admin-only platform management
- Subscription plan management
- Business management (suspend/unsuspend)
- User management (roles, activation)
- Global settings updates (commission %, sandbox mode)
- Platform-wide analytics and metrics
- Payment & revenue reporting
- Audit logging for all admin actions
"""

from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime, timedelta, date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, func, or_
from sqlalchemy.exc import IntegrityError

from app.models.user import User, RoleEnum
from app.models.business import Business
from app.models.plan import Plan
from app.models.subscription import Subscription, SubscriptionStatus
from app.models.payment import Payment
from app.models.booking import Booking, BookingStatus
from app.models.audit_log import AuditLog
from app.models.commission import Commission
from app.core.config import settings
from app.utils.exceptions import NotFound, Forbidden, Conflict

import logging

logger = logging.getLogger(__name__)


class AdminServiceError(Exception):
    pass


class AdminService:
    # -----------------------------------------------------------
    # PERMISSIONS
    # -----------------------------------------------------------
    async def _assert_admin(self, db: AsyncSession, user_id: int):
        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user or user.role != RoleEnum.admin:
            raise Forbidden("admin access required")

    async def _audit(self, db: AsyncSession, actor_id: int, action: str, meta: Optional[Dict[str, Any]] = None):
        log = AuditLog(
            actor_user_id=actor_id,
            action=action,
            meta=meta or {},
            created_at=datetime.utcnow(),
        )
        db.add(log)
        await db.commit()

    # -----------------------------------------------------------
    # PLAN MANAGEMENT
    # -----------------------------------------------------------
    async def create_plan(
        self,
        db: AsyncSession,
        actor_id: int,
        *,
        name: str,
        price: Decimal,
        billing_cycle: str,
        max_staff: Optional[int],
        max_services: Optional[int],
        max_monthly_bookings: Optional[int],
        max_reminders: Optional[int],
    ) -> Plan:
        await self._assert_admin(db, actor_id)

        plan = Plan(
            name=name.strip(),
            price=Decimal(str(price)),
            billing_cycle=billing_cycle,
            max_staff=max_staff,
            max_services=max_services,
            max_monthly_bookings=max_monthly_bookings,
            max_reminders=max_reminders,
        )

        db.add(plan)
        await db.commit()
        await db.refresh(plan)

        await self._audit(db, actor_id, "create_plan", {"plan_id": plan.id})

        return plan

    async def update_plan(self, db: AsyncSession, actor_id: int, plan_id: int, data: Dict[str, Any]) -> Plan:
        await self._assert_admin(db, actor_id)

        q = await db.execute(select(Plan).where(Plan.id == plan_id))
        plan = q.scalar_one_or_none()
        if not plan:
            raise NotFound("plan not found")

        for k, v in data.items():
            if hasattr(plan, k):
                setattr(plan, k, v)

        db.add(plan)
        await db.commit()
        await db.refresh(plan)

        await self._audit(db, actor_id, "update_plan", {"plan_id": plan_id})
        return plan

    async def delete_plan(self, db: AsyncSession, actor_id: int, plan_id: int) -> bool:
        await self._assert_admin(db, actor_id)

        await db.execute(delete(Plan).where(Plan.id == plan_id))
        await db.commit()

        await self._audit(db, actor_id, "delete_plan", {"plan_id": plan_id})
        return True

    async def list_plans(self, db: AsyncSession) -> List[Plan]:
        q = await db.execute(select(Plan).order_by(Plan.price))
        return q.scalars().all()

    # -----------------------------------------------------------
    # BUSINESS MANAGEMENT
    # -----------------------------------------------------------
    async def suspend_business(self, db: AsyncSession, actor_id: int, business_id: int) -> Business:
        await self._assert_admin(db, actor_id)

        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")

        biz.is_suspended = True
        db.add(biz)
        await db.commit()
        await db.refresh(biz)

        await self._audit(db, actor_id, "suspend_business", {"business_id": business_id})
        return biz

    async def unsuspend_business(self, db: AsyncSession, actor_id: int, business_id: int) -> Business:
        await self._assert_admin(db, actor_id)

        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")

        biz.is_suspended = False
        db.add(biz)
        await db.commit()
        await db.refresh(biz)

        await self._audit(db, actor_id, "unsuspend_business", {"business_id": business_id})
        return biz

    async def list_businesses(
        self,
        db: AsyncSession,
        *,
        q_text: Optional[str] = None,
        category: Optional[str] = None,
        suspended: Optional[bool] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Tuple[List[Business], int]:

        stmt = select(Business)
        if q_text:
            pattern = f"%{q_text}%"
            stmt = stmt.where(or_(Business.name.ilike(pattern), Business.address.ilike(pattern)))
        if category:
            stmt = stmt.where(Business.category == category)
        if suspended is not None:
            stmt = stmt.where(Business.is_suspended == suspended)

        total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        stmt = stmt.order_by(Business.created_at.desc()).limit(limit).offset(offset)

        rows = (await db.execute(stmt)).scalars().all()
        return rows, total

    # -----------------------------------------------------------
    # USER MANAGEMENT
    # -----------------------------------------------------------
    async def list_users(self, db: AsyncSession, *, role: Optional[RoleEnum] = None, active_only: bool = False) -> List[User]:
        stmt = select(User)
        if role:
            stmt = stmt.where(User.role == role)
        if active_only:
            stmt = stmt.where(User.is_active == True)

        q = await db.execute(stmt.order_by(User.created_at.desc()))
        return q.scalars().all()

    async def set_user_role(self, db: AsyncSession, actor_id: int, user_id: int, new_role: RoleEnum) -> User:
        await self._assert_admin(db, actor_id)

        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise NotFound("user not found")

        user.role = new_role
        db.add(user)
        await db.commit()
        await db.refresh(user)

        await self._audit(db, actor_id, "set_user_role", {"user_id": user_id, "new_role": new_role.value})
        return user

    async def deactivate_user(self, db: AsyncSession, actor_id: int, user_id: int) -> User:
        await self._assert_admin(db, actor_id)

        q = await db.execute(select(User).where(User.id == user_id))
        user = q.scalar_one_or_none()
        if not user:
            raise NotFound("user not found")

        user.is_active = False
        db.add(user)
        await db.commit()
        await db.refresh(user)

        await self._audit(db, actor_id, "deactivate_user", {"user_id": user_id})
        return user

    # -----------------------------------------------------------
    # SUBSCRIPTIONS
    # -----------------------------------------------------------
    async def list_subscriptions(self, db: AsyncSession) -> List[Subscription]:
        q = await db.execute(select(Subscription).order_by(Subscription.id.desc()))
        return q.scalars().all()

    async def admin_cancel_subscription(self, db: AsyncSession, actor_id: int, subscription_id: int) -> Subscription:
        await self._assert_admin(db, actor_id)

        q = await db.execute(select(Subscription).where(Subscription.id == subscription_id))
        sub = q.scalar_one_or_none()
        if not sub:
            raise NotFound("subscription not found")

        sub.status = SubscriptionStatus.cancelled
        sub.end_date = datetime.utcnow().date()
        db.add(sub)
        await db.commit()
        await db.refresh(sub)

        await self._audit(db, actor_id, "cancel_subscription", {"subscription_id": subscription_id})
        return sub

    async def override_subscription_limits(
        self,
        db: AsyncSession,
        actor_id: int,
        subscription_id: int,
        data: Dict[str, Any],
    ) -> Subscription:

        await self._assert_admin(db, actor_id)

        q = await db.execute(select(Subscription).where(Subscription.id == subscription_id))
        sub = q.scalar_one_or_none()
        if not sub:
            raise NotFound("subscription not found")

        for key, value in data.items():
            if hasattr(sub, key):
                setattr(sub, key, value)

        db.add(sub)
        await db.commit()
        await db.refresh(sub)

        await self._audit(db, actor_id, "override_subscription_limits", {"subscription_id": subscription_id, "data": data})
        return sub

    # -----------------------------------------------------------
    # PAYMENTS & REVENUE ANALYTICS
    # -----------------------------------------------------------
    async def platform_revenue_summary(
        self,
        db: AsyncSession,
        *,
        from_date: Optional[date] = None,
        to_date: Optional[date] = None,
    ) -> Dict[str, Any]:

        stmt = select(
            func.sum(Commission.fee_amount),
            func.count(Commission.id)
        )

        if from_date:
            stmt = stmt.where(Commission.created_at >= from_date)
        if to_date:
            stmt = stmt.where(Commission.created_at <= to_date)

        total_fee, total_records = (await db.execute(stmt)).first() or (0, 0)

        return {
            "total_commission_revenue": Decimal(total_fee or 0),
            "total_commission_records": int(total_records or 0),
        }

    async def booking_statistics(
        self,
        db: AsyncSession,
        *,
        from_date: Optional[date] = None,
        to_date: Optional[date] = None,
    ) -> Dict[str, Any]:

        stmt = select(
            func.count(Booking.id),
            func.count().filter(Booking.status == BookingStatus.completed),
            func.count().filter(Booking.status == BookingStatus.cancelled),
        )

        if from_date:
            stmt = stmt.where(Booking.created_at >= from_date)
        if to_date:
            stmt = stmt.where(Booking.created_at <= to_date)

        total, completed, cancelled = (await db.execute(stmt)).first()

        return {
            "total_bookings": total,
            "completed_bookings": completed,
            "cancelled_bookings": cancelled,
        }

    # -----------------------------------------------------------
    # GLOBAL SETTINGS
    # -----------------------------------------------------------
    async def set_commission_percent(self, db: AsyncSession, actor_id: int, percent: Decimal) -> Decimal:
        await self._assert_admin(db, actor_id)

        settings.COMMISSION_PERCENT = Decimal(str(percent))

        await self._audit(db, actor_id, "set_commission_percent", {"value": str(percent)})
        return settings.COMMISSION_PERCENT

    async def toggle_sandbox_mode(self, db: AsyncSession, actor_id: int, enabled: bool) -> bool:
        await self._assert_admin(db, actor_id)

        settings.SANDBOX_MODE = enabled

        await self._audit(db, actor_id, "toggle_sandbox_mode", {"enabled": enabled})
        return enabled

    async def set_default_sms_provider(self, db: AsyncSession, actor_id: int, provider: str) -> str:
        await self._assert_admin(db, actor_id)

        settings.DEFAULT_SMS_PROVIDER = provider

        await self._audit(db, actor_id, "set_default_sms_provider", {"provider": provider})
        return provider

    # -----------------------------------------------------------
    # AUDIT LOGS
    # -----------------------------------------------------------
    async def list_audit_logs(self, db: AsyncSession, limit: int = 200, offset: int = 0) -> List[AuditLog]:
        stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
        q = await db.execute(stmt)
        return q.scalars().all()


# Export singleton
admin_service = AdminService()
