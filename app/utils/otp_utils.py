import random
from datetime import datetime, timedelta
from app.core.config import settings


def generate_otp(code_len: int = 6) -> str:
    return "".join(str(random.randint(0, 9)) for _ in range(code_len))


def otp_expiry(minutes: int = 10):
    return datetime.now() + timedelta(minutes=minutes)
