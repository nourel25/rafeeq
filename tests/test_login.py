"""Logging in, and what a token is good for."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, update
from sqlalchemy.orm import Session, sessionmaker

from rafeeq import auth
from rafeeq.api.main import app
from rafeeq.api.services import get_services
from rafeeq.db.models import Customer, LoginCode, Staff


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session
        session.rollback()
        for table in (LoginCode, Staff):
            session.execute(delete(table))
        session.commit()


@pytest.fixture
def client(
    db: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("DEMO_LOGIN", "1")
    services = SimpleNamespace(sessions=sessionmaker(engine))
    app.dependency_overrides[get_services] = lambda: services
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def phone(db: Session) -> str:
    return db.get(Customer, 1).phone


def wrong(code: str) -> str:
    return "000000" if code != "000000" else "000001"


def test_customer_logs_in_with_the_code(client: TestClient, phone: str) -> None:
    code = client.post("/login/code", json={"phone": phone}).json()["demo_code"]
    response = client.post("/login", json={"phone": phone, "code": code})
    assert auth.read_token(response.json()["token"], "customer") == "1"
    # A code works once.
    again = client.post("/login", json={"phone": phone, "code": code})
    assert again.status_code == 401


def test_phone_can_be_typed_in_other_ways(db: Session, phone: str) -> None:
    arabic = phone.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    for typed in (f" {phone[:4]} {phone[4:]} ", phone.replace("+", "00"), arabic):
        assert auth.normalize_phone(typed) == phone


def test_five_wrong_codes_use_up_the_code(db: Session, phone: str) -> None:
    code = auth.new_login_code(db, phone)
    for _ in range(auth.CODE_ATTEMPTS):
        assert auth.redeem_login_code(db, phone, wrong(code)) is None
    assert auth.redeem_login_code(db, phone, code) is None


def test_old_code_does_not_work(db: Session, phone: str) -> None:
    code = auth.new_login_code(db, phone)
    before = datetime.now(UTC) - auth.CODE_LIFETIME - timedelta(seconds=1)
    db.execute(update(LoginCode).values(sent_at=before))
    db.commit()
    assert auth.redeem_login_code(db, phone, code) is None


def test_a_code_is_for_one_phone_and_is_not_sent_twice_in_a_minute(
    db: Session, phone: str
) -> None:
    code = auth.new_login_code(db, phone)
    assert auth.new_login_code(db, phone) is None
    assert auth.new_login_code(db, "+966599999999") is None
    other = db.get(Customer, 2).phone
    assert auth.redeem_login_code(db, other, code) is None
    assert auth.redeem_login_code(db, phone, code).id == 1


def test_no_codes_without_a_way_to_send_them(
    client: TestClient, phone: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEMO_LOGIN")
    assert client.post("/login/code", json={"phone": phone}).status_code == 503


def test_staff_login_locks_after_five_wrong_passwords(
    client: TestClient, db: Session
) -> None:
    auth.add_staff(db, "mona", "right password")
    db.commit()

    def log_in(password: str, username: str = "mona"):
        body = {"username": username, "password": password}
        return client.post("/login/staff", json=body)

    token = log_in("right password").json()["token"]
    assert auth.read_token(token, "staff") == "mona"
    assert log_in("right password", "nobody").status_code == 401
    for _ in range(auth.STAFF_ATTEMPTS):
        assert log_in("wrong").status_code == 401
    assert log_in("right password").status_code == 401

    past = datetime.now(UTC) - timedelta(seconds=1)
    db.execute(update(Staff).values(locked_until=past))
    db.commit()
    assert log_in("right password").status_code == 200


def test_bad_tokens_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    token = auth.create_token("customer", 1)
    assert auth.read_token(token, "customer") == "1"
    assert auth.read_token(token, "staff") is None

    claims = {"sub": "1", "role": "customer"}
    unsigned = jwt.encode({**claims, "exp": 9999999999}, "", algorithm="none")
    no_expiry = jwt.encode(claims, auth.auth_secret(), algorithm="HS256")
    expired = jwt.encode({**claims, "exp": 1}, auth.auth_secret(), algorithm="HS256")
    for bad in (unsigned, no_expiry, expired, "", "x.y.z"):
        assert auth.read_token(bad, "customer") is None

    monkeypatch.setenv("AUTH_SECRET", "another-secret-that-is-32-characters-long")
    assert auth.read_token(token, "customer") is None


def test_nobody_logs_in_without_a_real_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_SECRET", "change_me")
    with pytest.raises(RuntimeError):
        auth.create_token("customer", 1)
