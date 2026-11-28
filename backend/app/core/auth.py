"""Credential hashing and database-backed authorization."""

import asyncio
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models import RevokedToken, Role, User, UserRole
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

security_scheme = HTTPBearer(auto_error=False)
BUSINESS_ROLES = frozenset({"Bidder", "Foreign Bidder", "Department User"})


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=256 * 1024**2
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        method, salt_hex, expected = encoded.split("$")
        if method != "scrypt":
            return False
        actual = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt_hex),
            n=2**17,
            r=8,
            p=1,
            maxmem=256 * 1024**2,
        )
        return hmac.compare_digest(actual, bytes.fromhex(expected))
    except ValueError:
        return False


password_slots = asyncio.Semaphore(2)


async def check_credentials(password, encoded):
    async with password_slots:
        return await asyncio.to_thread(verify_password, password, encoded)


async def encode_credentials(password):
    async with password_slots:
        return await asyncio.to_thread(hash_password, password)


def signing_key():
    secret = settings.JWT_SECRET.get_secret_value()
    if len(secret.encode()) < 32:
        raise RuntimeError(
            "Set JWT_SECRET to a randomly generated secret of at least 32 bytes in backend/.env."
        )
    return secret


def credential_version(password_hash):
    return hmac.new(
        signing_key().encode(), password_hash.encode(), hashlib.sha256
    ).hexdigest()


def create_access_token(user):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user.id),
            "ver": credential_version(user.password_hash),
            "jti": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(hours=8),
            "iss": "clarifibids",
            "aud": "clarifibids-api",
        },
        signing_key(),
        algorithm="HS256",
    )


async def account_role(session, user_id):
    roles = (
        await session.scalars(
            select(Role.name).join(UserRole).where(UserRole.user_id == user_id)
        )
    ).all()
    return roles[0] if len(roles) == 1 else None


async def require_user(
    cred: HTTPAuthorizationCredentials | None = Depends(security_scheme),
):
    unauthorized = HTTPException(
        401, "Sign in with an active account.", headers={"WWW-Authenticate": "Bearer"}
    )
    if not cred:
        raise unauthorized
    try:
        payload = jwt.decode(
            cred.credentials,
            signing_key(),
            algorithms=["HS256"],
            issuer="clarifibids",
            audience="clarifibids-api",
            options={"require": ["sub", "iat", "exp", "iss", "aud", "ver", "jti"]},
        )
        user_id = UUID(payload["sub"])
        token_id = str(UUID(payload["jti"]))
    except (jwt.InvalidTokenError, ValueError):
        raise unauthorized from None

    async with AsyncSessionLocal() as session:
        if await session.get(RevokedToken, token_id):
            raise unauthorized
        user = await session.get(User, user_id)
        if (
            not user
            or not user.is_active
            or not (user.password_hash or "").startswith("scrypt$")
        ):
            raise unauthorized
        if not hmac.compare_digest(
            str(payload["ver"]), credential_version(user.password_hash)
        ):
            raise unauthorized
        role = await account_role(session, user.id)
        if not role:
            raise HTTPException(403, "An administrator must assign an account role.")
        return {
            "id": str(user.id),
            "username": user.username,
            "email": user.email,
            "role": role,
            "_token_id": token_id,
            "_expires": payload["exp"],
        }


async def require_admin_user(user=Depends(require_user)):
    if user["role"] != "ADMIN":
        raise HTTPException(403, "Administrator access required.")
    return user
