import re

GH_PATTERN = r"^(?:\+233|0)(\d{9})$"


def normalize_ghana_phone(phone: str) -> str:
    phone = phone.replace(" ", "").replace("-", "")
    m = re.match(GH_PATTERN, phone)
    if not m:
        raise ValueError("Invalid Ghana phone number")

    # always return +233 format
    return "+233" + m.group(1)
