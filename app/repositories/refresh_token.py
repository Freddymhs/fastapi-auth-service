from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.refresh_token import RefreshToken
from app.repositories.base import BaseRepository


class RefreshTokenRepository(BaseRepository[RefreshToken]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(RefreshToken, session)

    async def consume(self, token_id: UUID) -> RefreshToken | None:
        """Mark the token as used. None if it is unknown or was already used.

        A single UPDATE, so of several simultaneous requests only one gets the row.
        """
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.id == token_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=func.now())
            .returning(RefreshToken)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def revoke_family_of(self, token_id: UUID) -> None:
        family_id = (
            select(RefreshToken.family_id)
            .where(RefreshToken.id == token_id)
            .scalar_subquery()
        )
        stmt = (
            update(RefreshToken)
            .where(
                RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None)
            )
            .values(revoked_at=func.now())
            .execution_options(synchronize_session=False)
        )
        await self._session.execute(stmt)

    async def delete_expired_of(self, user_id: UUID) -> None:
        stmt = (
            delete(RefreshToken)
            .where(
                RefreshToken.user_id == user_id, RefreshToken.expires_at < func.now()
            )
            .execution_options(synchronize_session=False)
        )
        await self._session.execute(stmt)
