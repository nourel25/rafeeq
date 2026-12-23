"""Who is calling: one-time codes for customers, passwords for staff, and the signed
tokens both get after they log in."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from rafeeq.config import auth_secret
from rafeeq.db.models import Customer, LoginCode, Staff
from rafeeq.rag.normalize_ar import normalize_ar

Role = Literal["customer", "staff"]

TOKEN_LIFETIME = {"customer": timedelta(hours=2), "staff": timedelta(hours=8)}
CODE_LIFETIME = timedelta(minutes=5)
CODE_ATTEMPTS = 5
CODE_RESEND_AFTER = timedelta(minutes=1)
STAFF_ATTEMPTS = 5
STAFF_LOCK = timedelta(minutes=15)


# Tokens


def create_token(role: Role, subject: str | int) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": str(subject),
        "role": role,
        "iat": now,
        "exp": now + TOKEN_LIFETIME[role],
    }
    return jwt.encode(claims, auth_secret(), algorithm="HS256")


def read_token(token: str, role: Role) -> str | None:
    """The subject of a valid token for this role. A customer token never works
    for staff, or the other way round."""
    try:
        claims = jwt.decode(
            token,
            auth_secret(),
            algorithms=["HS256"],
            options={"require": ["exp", "sub", "role"]},
        )
    except jwt.InvalidTokenError:
        return None
    return claims["sub"] if claims["role"] == role else None


# Customers


def normalize_phone(phone: str) -> str:
    digits = "".join(c for c in normalize_ar(phone) if c.isdigit() or c == "+")
    return f"+{digits.removeprefix('00')}" if digits.startswith("00") else digits


def _code_hash(customer_id: int, code: str) -> str:
    # Six digits are easy to guess from a plain hash, so the secret goes in too.
    message = f"{customer_id}:{code}".encode()
    return hmac.new(auth_secret().encode(), message, hashlib.sha256).hexdigest()


def new_login_code(session: Session, phone: str) -> str | None:
    """A code to send to this phone. None for an unknown phone, or when one was sent
    less than a minute ago. The caller must not tell those cases apart."""
    now = datetime.now(UTC)
    # The lock makes two requests at once take turns.
    customer = session.scalar(
        select(Customer)
        .where(Customer.phone == normalize_phone(phone))
        .with_for_update()
    )
    if customer is None:
        return None
    sent = LoginCode.customer_id == customer.id
    just_sent = select(LoginCode.id).where(
        sent, LoginCode.sent_at > now - CODE_RESEND_AFTER
    )
    if session.scalar(just_sent):
        session.rollback()
        return None
    row = session.scalar(select(LoginCode).where(sent))
    if row is None:
        row = LoginCode(customer_id=customer.id)
        session.add(row)
    code = f"{secrets.randbelow(10**6):06d}"
    row.code_hash = _code_hash(customer.id, code)
    row.sent_at = now
    row.attempts_left = CODE_ATTEMPTS
    session.commit()
    return code


def redeem_login_code(session: Session, phone: str, code: str) -> Customer | None:
    """The customer, if the code is right. A code works once, and only for a while."""
    row = session.scalar(
        select(LoginCode)
        .join(Customer)
        .where(
            Customer.phone == normalize_phone(phone),
            LoginCode.sent_at > datetime.now(UTC) - CODE_LIFETIME,
            LoginCode.attempts_left > 0,
        )
        .with_for_update(of=LoginCode)
    )
    if row is None:
        session.rollback()
        return None
    customer = session.get(Customer, row.customer_id)
    expected = _code_hash(customer.id, normalize_ar(code).strip())
    if not hmac.compare_digest(row.code_hash, expected):
        row.attempts_left -= 1
        session.commit()
        return None
    session.delete(row)
    session.commit()
    return customer


# Staff


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${key.hex()}"


def _password_matches(password: str, stored: str) -> bool:
    salt = bytes.fromhex(stored.split("$")[0])
    return hmac.compare_digest(stored, hash_password(password, salt))


def add_staff(session: Session, username: str, password: str) -> None:
    session.add(Staff(username=username, password_hash=hash_password(password)))


def check_staff_password(session: Session, username: str, password: str) -> bool:
    """Five wrong passwords in a row lock the account for a while."""
    now = datetime.now(UTC)
    staff = session.scalar(
        select(Staff)
        .where(
            Staff.username == username,
            or_(Staff.locked_until.is_(None), Staff.locked_until <= now),
        )
        .with_for_update()
    )
    if staff is None:
        hash_password(password)  # As slow as a real check, so names do not leak.
        session.rollback()
        return False
    correct = _password_matches(password, staff.password_hash)
    staff.failed_logins = 0 if correct else staff.failed_logins + 1
    if staff.failed_logins >= STAFF_ATTEMPTS:
        staff.failed_logins = 0
        staff.locked_until = now + STAFF_LOCK
    session.commit()
    return correct
