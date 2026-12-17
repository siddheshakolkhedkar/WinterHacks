from functools import lru_cache

from fastapi import HTTPException
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import PatientProfile, User
from app.models.accounts import PatientStatus, UserRole
from app.schemas.onboarding import Credentials

passwords = PasswordHash((Argon2Hasher(),))


@lru_cache
def dummy_hash() -> str:
    return passwords.hash("Unusable timing equalization value.")


def register(db: Session, credentials: Credentials) -> User:
    password = credentials.password.get_secret_value()
    if credentials.name is None or len(password) < 12:
        raise HTTPException(422, "A name and a password of at least 12 characters are required.")
    user = User(
        full_name=credentials.name, email=credentials.email,
        password_hash=passwords.hash(password), role=credentials.role,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "uq_users_email_lower":
            raise HTTPException(409, "An account already exists for this email.") from None
        raise
    if user.role == UserRole.PATIENT:
        db.add(PatientProfile(
            user_id=user.id, created_by=user.id, full_name=user.full_name, status=PatientStatus.ACTIVE,
        ))
        db.flush()
    return user


def login(db: Session, credentials: Credentials) -> User:
    user = db.scalar(select(User).where(func.lower(User.email) == credentials.email))
    has_password = user is not None and user.password_hash is not None
    valid, replacement = passwords.verify_and_update(
        credentials.password.get_secret_value(), user.password_hash if has_password else dummy_hash(),
    )
    if not valid or not has_password or user.role != credentials.role:
        raise HTTPException(401, "Invalid email, password, or role.")
    if replacement:
        user.password_hash = replacement
    return user
