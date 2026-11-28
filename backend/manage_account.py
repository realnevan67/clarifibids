"""Provision or reset a local account and assign its server-side role."""

import argparse
import asyncio
import getpass

from app.core.auth import BUSINESS_ROLES, encode_credentials
from app.core.database import AsyncSessionLocal
from app.models import Role, User, UserRole
from setup_db import ensure_database_initialized
from sqlalchemy import delete, select


async def provision(username, role_name, password):
    await ensure_database_initialized()
    password_hash = await encode_credentials(password)
    async with AsyncSessionLocal() as session:
        role = await session.scalar(select(Role).where(Role.name == role_name))
        user = await session.scalar(
            select(User).where(User.username == username).with_for_update()
        )
        if user is None:
            user = User(username=username)
            session.add(user)
        user.password_hash = password_hash
        user.is_active = True
        await session.flush()
        await session.execute(delete(UserRole).where(UserRole.user_id == user.id))
        session.add(UserRole(user_id=user.id, role_id=role.id))
        await session.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("role", choices=sorted(BUSINESS_ROLES | {"ADMIN"}))
    args = parser.parse_args()
    if not 3 <= len(args.username) <= 50:
        parser.error("Username must contain 3–50 characters.")
    password = getpass.getpass("New password: ")
    if (
        not 12 <= len(password) <= 128
        or getpass.getpass("Confirm password: ") != password
    ):
        parser.error("Use 12–128 characters and enter the same password twice.")
    asyncio.run(provision(args.username, args.role, password))
    print(f"Account {args.username} is active with role {args.role}.")


if __name__ == "__main__":
    main()
