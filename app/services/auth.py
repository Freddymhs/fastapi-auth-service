from uuid import UUID, uuid4

import jwt
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DomainValidationError, NotFoundError
from app.core.guards import AuthError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    refresh_token_expiry,
    refresh_token_id,
    token_user_id,
    verify_password,
)
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.repositories.refresh_token import RefreshTokenRepository
from app.repositories.user import UserRepository
from app.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)

EMAIL_TAKEN = "Email already registered"
EMAIL_INDEX = "ix_users_email"


def _user_role_str(role: UserRole | str) -> str:
    return role.value if isinstance(role, UserRole) else role


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self._repo = UserRepository(session)
        self._refresh_tokens = RefreshTokenRepository(session)
        self._session = session

    async def register(self, data: RegisterRequest) -> UserResponse:
        existing = await self._repo.get_by_email(data.email)
        if existing:
            raise DomainValidationError(EMAIL_TAKEN)

        user = User(
            email=data.email,
            hashed_password=await run_in_threadpool(hash_password, data.password),
            full_name=data.full_name,
            role=UserRole.USER,
        )
        try:
            created = await self._repo.create(user)
        except IntegrityError as err:
            if EMAIL_INDEX not in str(err.orig):
                raise
            # Another request registered the same email after the check above.
            raise DomainValidationError(EMAIL_TAKEN) from err
        return UserResponse(
            id=str(created.id),
            email=created.email,
            full_name=created.full_name,
            role=_user_role_str(created.role),
            is_active=created.is_active,
        )

    async def login(self, data: LoginRequest) -> TokenResponse:
        user = await self._repo.get_by_email(data.email)
        password_matches = await run_in_threadpool(
            verify_password, data.password, user.hashed_password if user else None
        )
        if not user or not password_matches:
            raise AuthError("Invalid credentials")

        if not user.is_active:
            raise AuthError("Account is disabled")

        return await self._issue_tokens(user, family_id=uuid4())

    async def refresh(self, data: RefreshRequest) -> TokenResponse:
        token_id, user_id = self._read_refresh_token(data.refresh_token)

        # One refresh or logout per user at a time: revoking a session has to see the
        # token that a simultaneous refresh is issuing.
        user = await self._repo.get_locked(user_id)
        used = await self._refresh_tokens.consume(token_id)
        if used is None:
            await self._refresh_tokens.revoke_family_of(token_id)
            # The error below rolls the request back; the revocation has to survive it.
            await self._session.commit()
            raise AuthError("Invalid refresh token")

        if not user:
            raise NotFoundError("User")

        if not user.is_active:
            raise AuthError("Account is disabled")

        return await self._issue_tokens(user, family_id=used.family_id)

    async def logout(self, data: RefreshRequest) -> None:
        token_id, user_id = self._read_refresh_token(data.refresh_token)
        await self._repo.get_locked(user_id)
        await self._refresh_tokens.revoke_family_of(token_id)

    def _read_refresh_token(self, token: str) -> tuple[UUID, UUID]:
        try:
            payload = decode_token(token)
            token_ids = refresh_token_id(payload), token_user_id(payload)
        except jwt.ExpiredSignatureError as err:
            raise AuthError("Refresh token expired") from err
        except jwt.InvalidTokenError as err:
            raise AuthError("Invalid refresh token") from err

        if payload.get("type") != "refresh":
            raise AuthError("Invalid token type")
        return token_ids

    async def _issue_tokens(self, user: User, *, family_id: UUID) -> TokenResponse:
        subject = str(user.id)
        await self._refresh_tokens.delete_expired_of(user.id)
        stored = await self._refresh_tokens.create(
            RefreshToken(
                family_id=family_id, user_id=user.id, expires_at=refresh_token_expiry()
            )
        )
        return TokenResponse(
            access_token=create_access_token(
                subject, extra={"role": _user_role_str(user.role)}
            ),
            refresh_token=create_refresh_token(
                subject, token_id=stored.id, expires_at=stored.expires_at
            ),
        )

    async def get_me(self, user_id: UUID) -> UserResponse:
        user = await self._repo.get(user_id)
        if not user:
            raise NotFoundError("User")

        return UserResponse(
            id=str(user.id),
            email=user.email,
            full_name=user.full_name,
            role=_user_role_str(user.role),
            is_active=user.is_active,
        )
