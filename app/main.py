from fastapi import FastAPI
from app.core.config import settings
from app.core.logging import logger
from app.api.routers import auth as auth_router, business as business_router, booking as booking_router, availability as availability_router, payments as payments_router
from app.db.session import engine, Base
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title=settings.APP_NAME)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.ENV != "production" else [],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

app.include_router(auth_router.router)
app.include_router(business_router.router)
app.include_router(booking_router.router)
app.include_router(availability_router.router)
app.include_router(payments_router.router)

@app.on_event("startup")
async def startup():
    logger.info("Starting up...")
    if settings.ENV != "production":
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

@app.on_event("shutdown")
async def shutdown():
    logger.info("Shutting down...")


# User Service

# Business Service

# Operating Hours Service

# Holiday Service

# Staff Service

# Staff Availability Service

# Service Catalog Service

# Booking / Scheduling Service

# Availability Engine Service

# Payment Service

# Commission Service

# Subscription Service

# Reminder Service

# Notification Service (SMS + WA + Email)

# Admin Service

# System Analytics Service

# Webhook Event Handler Service

# Payout Service (already delivered — will include enhanced version)