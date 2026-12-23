"""Log in, and find out who sent a request."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from rafeeq import auth
from rafeeq.api.services import Services, get_services
from rafeeq.config import demo_login

router = APIRouter(prefix="/login")
ServicesDep = Annotated[Services, Depends(get_services)]
Bearer = Annotated[
    HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
]


def _subject(bearer: HTTPAuthorizationCredentials | None, role: auth.Role) -> str:
    subject = auth.read_token(bearer.credentials, role) if bearer else None
    if subject is None:
        raise HTTPException(401, "log in first")
    return subject


def current_customer(bearer: Bearer) -> int:
    return int(_subject(bearer, "customer"))


def current_staff(bearer: Bearer) -> str:
    return _subject(bearer, "staff")


CustomerId = Annotated[int, Depends(current_customer)]
StaffName = Annotated[str, Depends(current_staff)]


class CodeRequest(BaseModel):
    phone: str = Field(min_length=5, max_length=30)


class CodeSent(BaseModel):
    demo_code: str | None = None


class CustomerLogin(CodeRequest):
    code: str = Field(min_length=1, max_length=20)


class StaffLogin(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class LoggedIn(BaseModel):
    token: str
    name: str


@router.post("/code")
def send_code(request: CodeRequest, services: ServicesDep) -> CodeSent:
    """With an SMS provider the answer is the same for a phone we do not know. In
    the demo there is none, so the code comes back here."""
    if not demo_login():
        raise HTTPException(503, "no SMS provider is connected")
    with services.sessions() as db:
        return CodeSent(demo_code=auth.new_login_code(db, request.phone))


@router.post("")
def log_in(request: CustomerLogin, services: ServicesDep) -> LoggedIn:
    with services.sessions() as db:
        customer = auth.redeem_login_code(db, request.phone, request.code)
        if customer is None:
            raise HTTPException(401, "wrong or expired code")
        token = auth.create_token("customer", customer.id)
        return LoggedIn(token=token, name=customer.name)


@router.post("/staff")
def log_in_staff(request: StaffLogin, services: ServicesDep) -> LoggedIn:
    with services.sessions() as db:
        if not auth.check_staff_password(db, request.username, request.password):
            raise HTTPException(401, "wrong name or password, or the account is locked")
    token = auth.create_token("staff", request.username)
    return LoggedIn(token=token, name=request.username)
