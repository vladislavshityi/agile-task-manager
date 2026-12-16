import uuid

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, joinedload

from app.modules.analysis.models import (
    Analysis,
    AnalysisAccess,
    AnalysisFragment,
    AnalysisInvitation,
    AnalysisRevision,
    AnalysisVisibility,
)
from app.modules.workspaces.models import Membership


class AnalysisRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_visible(
        self, workspace_id: uuid.UUID, user_id: uuid.UUID, *, is_admin: bool
    ) -> list[tuple[Analysis, int]]:
        latest = (
            select(func.max(AnalysisRevision.number))
            .where(AnalysisRevision.analysis_id == Analysis.id)
            .correlate(Analysis)
            .scalar_subquery()
        )
        stmt = (
            select(Analysis, latest)
            .where(Analysis.workspace_id == workspace_id)
            .options(joinedload(Analysis.created_by))
            .order_by(Analysis.created_at.desc(), Analysis.id)
        )
        if not is_admin:
            invited = (
                select(AnalysisInvitation.analysis_id)
                .where(
                    AnalysisInvitation.analysis_id == Analysis.id,
                    AnalysisInvitation.user_id == user_id,
                )
                .exists()
            )
            stmt = stmt.where(
                or_(
                    Analysis.created_by_id == user_id,
                    Analysis.visibility == AnalysisVisibility.workspace,
                    invited,
                )
            )
        return [(analysis, number) for analysis, number in (await self.session.execute(stmt)).all()]

    async def get(self, analysis_id: uuid.UUID, *, lock: bool = False) -> Analysis | None:
        stmt = (
            select(Analysis)
            .where(Analysis.id == analysis_id)
            .options(joinedload(Analysis.created_by))
        )
        if lock:
            stmt = stmt.with_for_update(of=Analysis)
        return await self.session.scalar(stmt)

    async def add(self, analysis: Analysis) -> None:
        self.session.add(analysis)
        await self.session.flush()

    async def delete(self, analysis: Analysis) -> None:
        await self.session.delete(analysis)

    async def invitation_access(
        self, analysis_id: uuid.UUID, user_id: uuid.UUID
    ) -> AnalysisAccess | None:
        return await self.session.scalar(
            select(AnalysisInvitation.access).where(
                AnalysisInvitation.analysis_id == analysis_id,
                AnalysisInvitation.user_id == user_id,
            )
        )

    async def invitations(self, analysis_id: uuid.UUID) -> list[AnalysisInvitation]:
        rows = await self.session.scalars(
            select(AnalysisInvitation)
            .where(AnalysisInvitation.analysis_id == analysis_id)
            .order_by(AnalysisInvitation.user_id)
        )
        return list(rows)

    async def lock_member_ids(
        self, workspace_id: uuid.UUID, user_ids: set[uuid.UUID]
    ) -> set[uuid.UUID]:
        rows = await self.session.scalars(
            select(Membership.user_id)
            .where(Membership.workspace_id == workspace_id, Membership.user_id.in_(user_ids))
            .order_by(Membership.user_id)
            .with_for_update(read=True, key_share=True)
        )
        return set(rows)

    async def replace_invitations(
        self, analysis_id: uuid.UUID, invitations: list[AnalysisInvitation]
    ) -> None:
        await self.session.execute(
            delete(AnalysisInvitation).where(AnalysisInvitation.analysis_id == analysis_id)
        )
        self.session.add_all(invitations)
        await self.session.flush()

    async def latest_number(self, analysis_id: uuid.UUID) -> int:
        return (
            await self.session.scalar(
                select(func.max(AnalysisRevision.number)).where(
                    AnalysisRevision.analysis_id == analysis_id
                )
            )
            or 0
        )

    async def add_revision(
        self, revision: AnalysisRevision, fragments: list[AnalysisFragment]
    ) -> None:
        self.session.add(revision)
        await self.session.flush()
        self.session.add_all(fragments)
        await self.session.flush()

    async def revisions(self, analysis_id: uuid.UUID) -> list[AnalysisRevision]:
        rows = await self.session.scalars(
            select(AnalysisRevision)
            .where(AnalysisRevision.analysis_id == analysis_id)
            .options(
                defer(AnalysisRevision.text, raiseload=True),
                joinedload(AnalysisRevision.created_by),
            )
            .order_by(AnalysisRevision.number.desc())
        )
        return list(rows)

    async def get_revision(self, analysis_id: uuid.UUID, number: int) -> AnalysisRevision | None:
        return await self.session.scalar(
            select(AnalysisRevision)
            .where(AnalysisRevision.analysis_id == analysis_id, AnalysisRevision.number == number)
            .options(joinedload(AnalysisRevision.created_by))
        )

    async def fragments(self, revision_id: uuid.UUID) -> list[AnalysisFragment]:
        rows = await self.session.scalars(
            select(AnalysisFragment)
            .where(AnalysisFragment.revision_id == revision_id)
            .order_by(AnalysisFragment.number)
        )
        return list(rows)
