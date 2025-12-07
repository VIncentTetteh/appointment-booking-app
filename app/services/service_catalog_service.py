# File: app/services/service_catalog_service.py
"""
Service Catalog Service

Responsibilities:
- CRUD for business services
- Enforce subscription plan limits (max services)
- Search, filter, list
- Assign/unassign services to staff
- Soft/hard deletion
- Full permission checks (owner/admin)
"""

from typing import Optional, List, Tuple, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_, func, delete
from sqlalchemy.exc import IntegrityError
import logging

from app.models.service import Service
from app.models.staff import Staff
from app.models.staff import StaffService as StaffServiceModel
from app.models.business import Business
from app.models.subscription import Subscription
from app.models.user import User, RoleEnum

from app.utils.pagination import PaginationParams
from app.utils.exceptions import NotFound, Forbidden, Conflict

logger = logging.getLogger(__name__)


class ServiceCatalogServiceError(Exception):
    pass


class ServiceCatalogService:

    # ---------------------------------------------------------
    # CREATE SERVICE
    # ---------------------------------------------------------
    async def create_service(
        self,
        db: AsyncSession,
        business_id: int,
        actor_id: Optional[int],
        *,
        name: str,
        duration_minutes: int,
        price: float,
        description: Optional[str] = None,
        category: Optional[str] = None,
        online_payment_required: bool = False,
    ) -> Service:
        # validate business exists
        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        if not biz:
            raise NotFound("business not found")

        # permission
        if not await self._is_owner_or_admin(db, actor_id, biz.owner_id):
            raise Forbidden("not allowed to create service")

        # validate limits
        await self._check_subscription_service_limit(db, business_id)

        # validate inputs
        if duration_minutes <= 0:
            raise ServiceCatalogServiceError("duration must be > 0 minutes")
        if price < 0:
            raise ServiceCatalogServiceError("price must be >= 0")

        category = category.strip().lower() if category else None

        # ensure unique name per business
        exists_q = await db.execute(
            select(Service).where(
                Service.business_id == business_id,
                func.lower(Service.name) == name.strip().lower(),
                Service.is_active == True,
            )
        )
        if exists_q.scalar_one_or_none():
            raise Conflict("service name already exists for this business")

        svc = Service(
            business_id=business_id,
            name=name.strip(),
            duration_minutes=duration_minutes,
            price=price,
            description=description,
            category=category,
            online_payment_required=online_payment_required,
            is_active=True,
        )
        db.add(svc)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(svc)
            return svc
        except IntegrityError as exc:
            await db.rollback()
            logger.exception("failed creating service: %s", exc)
            raise ServiceCatalogServiceError("db error creating service")

    # ---------------------------------------------------------
    # UPDATE SERVICE
    # ---------------------------------------------------------
    async def update_service(
        self,
        db: AsyncSession,
        service_id: int,
        actor_id: Optional[int],
        data: Dict[str, Any],
    ) -> Service:
        q = await db.execute(select(Service).where(Service.id == service_id))
        svc = q.scalar_one_or_none()
        if not svc:
            raise NotFound("service not found")

        # permission: owner/admin of this business
        if not await self._is_owner_or_admin(db, actor_id, svc.business_id):
            raise Forbidden("not allowed to update service")

        # apply updates
        if "name" in data:
            new_name = data["name"].strip()
            # check unique
            dup_q = await db.execute(
                select(Service).where(
                    Service.business_id == svc.business_id,
                    func.lower(Service.name) == new_name.lower(),
                    Service.id != svc.id,
                    Service.is_active == True,
                )
            )
            if dup_q.scalar_one_or_none():
                raise Conflict("another service with same name exists")
            svc.name = new_name

        if "duration_minutes" in data:
            if int(data["duration_minutes"]) <= 0:
                raise ServiceCatalogServiceError("duration must be > 0")
            svc.duration_minutes = int(data["duration_minutes"])

        if "price" in data:
            price = float(data["price"])
            if price < 0:
                raise ServiceCatalogServiceError("price must be >= 0")
            svc.price = price

        if "description" in data:
            svc.description = data["description"]

        if "category" in data:
            cat = data["category"]
            svc.category = cat.strip().lower() if cat else None

        if "online_payment_required" in data:
            svc.online_payment_required = bool(data["online_payment_required"])

        db.add(svc)
        await db.commit()
        await db.refresh(svc)
        return svc

    # ---------------------------------------------------------
    # DELETE SERVICE (soft/hard)
    # ---------------------------------------------------------
    async def delete_service(self, db: AsyncSession, service_id: int, actor_id: Optional[int], hard: bool = False) -> bool:
        q = await db.execute(select(Service).where(Service.id == service_id))
        svc = q.scalar_one_or_none()
        if not svc:
            raise NotFound("service not found")

        if not await self._is_owner_or_admin(db, actor_id, svc.business_id):
            raise Forbidden("not allowed to delete service")

        if hard:
            # only admin can hard delete
            if not await self._is_admin(db, actor_id):
                raise Forbidden("only admins can hard delete services")
            await db.execute(delete(Service).where(Service.id == service_id))
            await db.commit()
            return True

        # soft delete
        svc.is_active = False
        db.add(svc)
        await db.commit()
        return True

    # ---------------------------------------------------------
    # GET SERVICE
    # ---------------------------------------------------------
    async def get_service(self, db: AsyncSession, service_id: int) -> Service:
        q = await db.execute(select(Service).where(Service.id == service_id))
        svc = q.scalar_one_or_none()
        if not svc:
            raise NotFound("service not found")
        return svc

    # ---------------------------------------------------------
    # LIST SERVICES
    # ---------------------------------------------------------
    async def list_services(
        self,
        db: AsyncSession,
        business_id: int,
        q_text: Optional[str] = None,
        category: Optional[str] = None,
        pagination: Optional[PaginationParams] = None,
    ) -> Tuple[List[Service], int]:
        stmt = select(Service).where(Service.business_id == business_id, Service.is_active == True)

        if q_text:
            like = f"%{q_text}%"
            stmt = stmt.where(or_(Service.name.ilike(like), Service.description.ilike(like), Service.category.ilike(like)))

        if category:
            stmt = stmt.where(Service.category == category.strip().lower())

        # total
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await db.execute(count_stmt)).scalar_one()

        # pagination
        if pagination:
            stmt = stmt.offset(pagination.offset).limit(pagination.size)
        else:
            stmt = stmt.limit(200)

        rs = await db.execute(stmt.order_by(Service.name))
        return rs.scalars().all(), total

    # ---------------------------------------------------------
    # ASSIGN SERVICE TO STAFF
    # ---------------------------------------------------------
    async def assign_service_to_staff(self, db: AsyncSession, service_id: int, staff_id: int, actor_id: Optional[int]) -> StaffServiceModel:
        # load service
        q1 = await db.execute(select(Service).where(Service.id == service_id))
        svc = q1.scalar_one_or_none()
        if not svc:
            raise NotFound("service not found")

        # load staff
        q2 = await db.execute(select(Staff).where(Staff.id == staff_id))
        staff = q2.scalar_one_or_none()
        if not staff:
            raise NotFound("staff not found")

        # ensure same business
        if svc.business_id != staff.business_id:
            raise ServiceCatalogServiceError("service and staff belong to different businesses")

        # permission
        if not await self._is_owner_or_admin(db, actor_id, svc.business_id):
            raise Forbidden("not allowed to assign service to staff")

        # check existence
        exists_q = await db.execute(
            select(StaffServiceModel).where(
                StaffServiceModel.staff_id == staff_id,
                StaffServiceModel.service_id == service_id,
            )
        )
        exists = exists_q.scalar_one_or_none()
        if exists:
            return exists

        mapping = StaffServiceModel(staff_id=staff_id, service_id=service_id)
        db.add(mapping)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(mapping)
        except IntegrityError:
            await db.rollback()
            # fetch again for safety
            q3 = await db.execute(
                select(StaffServiceModel).where(
                    StaffServiceModel.staff_id == staff_id,
                    StaffServiceModel.service_id == service_id
                )
            )
            return q3.scalar_one_or_none()
        return mapping

    # ---------------------------------------------------------
    # REMOVE SERVICE FROM STAFF
    # ---------------------------------------------------------
    async def remove_service_from_staff(self, db: AsyncSession, service_id: int, staff_id: int, actor_id: Optional[int]) -> bool:
        q1 = await db.execute(select(Service).where(Service.id == service_id))
        svc = q1.scalar_one_or_none()
        if not svc:
            raise NotFound("service not found")

        q2 = await db.execute(select(Staff).where(Staff.id == staff_id))
        staff = q2.scalar_one_or_none()
        if not staff:
            raise NotFound("staff not found")

        if svc.business_id != staff.business_id:
            raise ServiceCatalogServiceError("service and staff belong to different businesses")

        if not await self._is_owner_or_admin(db, actor_id, svc.business_id):
            raise Forbidden("not allowed to remove service from staff")

        await db.execute(
            delete(StaffServiceModel).where(
                StaffServiceModel.service_id == service_id,
                StaffServiceModel.staff_id == staff_id,
            )
        )
        await db.commit()
        return True

    # ---------------------------------------------------------
    # CHECK SUBSCRIPTION LIMIT: MAX SERVICES
    # ---------------------------------------------------------
    async def _check_subscription_service_limit(self, db: AsyncSession, business_id: int) -> None:
        # fetch subscription row
        q = await db.execute(select(Subscription).where(Subscription.business_id == business_id))
        sub = q.scalar_one_or_none()
        if not sub:
            return  # trial or default plan → unlimited or handled elsewhere

        max_services = sub.max_services  # your model should provide this
        if not max_services:
            return

        # count active services
        q2 = await db.execute(
            select(func.count()).select_from(
                select(Service).where(Service.business_id == business_id, Service.is_active == True).subquery()
            )
        )
        count = q2.scalar_one()
        if count >= max_services:
            raise Forbidden("subscription service limit reached")

    # ---------------------------------------------------------
    # PERMISSION HELPERS
    # ---------------------------------------------------------
    async def _is_admin(self, db: AsyncSession, user_id: Optional[int]) -> bool:
        if not user_id:
            return False
        q = await db.execute(select(User).where(User.id == user_id))
        u = q.scalar_one_or_none()
        return u and u.role == RoleEnum.admin

    async def _is_owner_of_business(self, db: AsyncSession, user_id: Optional[int], business_id: int) -> bool:
        if not user_id:
            return False
        q = await db.execute(select(Business).where(Business.id == business_id))
        biz = q.scalar_one_or_none()
        return biz and biz.owner_id == user_id

    async def _is_owner_or_admin(self, db: AsyncSession, user_id: Optional[int], business_id: int) -> bool:
        return await self._is_admin(db, user_id) or await self._is_owner_of_business(db, user_id, business_id)


# singleton instance
service_catalog_service = ServiceCatalogService()
