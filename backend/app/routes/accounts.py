from collections import OrderedDict
from datetime import datetime, timezone
from time import monotonic
from typing import Any

from app.core.auth import (
    account_role,
    check_credentials,
    create_access_token,
    encode_credentials,
    require_user,
)
from app.core.database import AsyncSessionLocal
from app.models import RevokedToken, Role, User, UserRole
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

router = APIRouter()


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    email: str = Field(..., min_length=5, max_length=100)
    password: str = Field(..., min_length=12, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=1, max_length=128)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, Any]


def auth_response(user, role):
    return AuthResponse(
        access_token=create_access_token(user),
        user={
            "id": str(user.id),
            "username": user.username,
            "email": user.email,
            "role": role,
        },
    )


auth_attempts = OrderedDict()


def limit_auth_requests(request: Request, operation: str):
    key = (operation, request.client.host if request.client else "unknown")
    now = monotonic()
    while auth_attempts and next(iter(auth_attempts.values()))[0] <= now:
        auth_attempts.popitem(last=False)
    if key not in auth_attempts and len(auth_attempts) >= 4096:
        raise HTTPException(
            429,
            "Authentication is busy. Try again shortly.",
            headers={"Retry-After": "60"},
        )
    until, count = auth_attempts.get(key, (now + 60, 0))
    if count >= (8 if operation == "login" else 4):
        raise HTTPException(
            429,
            "Too many requests. Try again shortly.",
            headers={"Retry-After": str(max(1, int(until - now)))},
        )
    auth_attempts[key] = (until, count + 1)


@router.post("/api/v1/auth/register", response_model=AuthResponse)
async def register_user(req: RegisterRequest, request: Request):
    limit_auth_requests(request, "register")
    password_hash = await encode_credentials(req.password)
    async with AsyncSessionLocal() as session:
        role = await session.scalar(select(Role).where(Role.name == "Bidder"))
        user = User(
            username=req.username,
            email=req.email,
            password_hash=password_hash,
            is_active=True,
        )
        session.add(user)
        try:
            await session.flush()
            session.add(UserRole(user_id=user.id, role_id=role.id))
            await session.commit()
        except IntegrityError:
            raise HTTPException(
                409, "The username or email is already registered."
            ) from None
        return auth_response(user, role.name)


@router.post("/api/v1/auth/login", response_model=AuthResponse)
async def login_user(req: LoginRequest, request: Request):
    limit_auth_requests(request, "login")
    async with AsyncSessionLocal() as session:
        user = await session.scalar(select(User).where(User.username == req.username))
        if (
            not user
            or not user.is_active
            or not await check_credentials(req.password, user.password_hash or "")
        ):
            raise HTTPException(401, "Invalid username or password.")
        role = await account_role(session, user.id)
        if not role:
            raise HTTPException(403, "An administrator must assign an account role.")
        return auth_response(user, role)


@router.get("/api/v1/auth/me")
async def get_me(user=Depends(require_user)):
    return {key: value for key, value in user.items() if not key.startswith("_")}


@router.post("/api/v1/auth/logout", status_code=204)
async def logout(user=Depends(require_user)):
    async with AsyncSessionLocal() as session:
        await session.execute(
            delete(RevokedToken).where(
                RevokedToken.expires_at <= datetime.now(timezone.utc)
            )
        )
        await session.execute(
            insert(RevokedToken)
            .values(
                token_id=user["_token_id"],
                expires_at=datetime.fromtimestamp(user["_expires"], timezone.utc),
            )
            .on_conflict_do_nothing()
        )
        await session.commit()
