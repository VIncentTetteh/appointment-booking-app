from passlib.context import CryptContext

pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(pw: str) -> str:
    return pwd.hash(pw)


def verify_password(raw: str, hashed: str) -> bool:
    return pwd.verify(raw, hashed)
