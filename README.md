# Appointments Platform - FastAPI Scaffold

This repository is an assembled scaffold of the Appointment & Booking Scheduling System described in the conversation.
It includes async SQLAlchemy, JWT auth, availability engine, Paystack integration, reminders, payouts, and background scheduler stubs.

**Before running**:
- Copy `.env.example` to `.env` and fill secrets (DATABASE_URL, JWT_SECRET, PAYSTACK_SECRET).
- Apply Alembic migrations (alembic folder provided as starting point).
- Start Postgres and then run `uvicorn app.main:app --reload` for development.

Folder structure (partial):
- app/
  - api/routers/
  - core/
  - db/
  - models/
  - schemas/
  - services/
  - utils/
