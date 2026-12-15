import uuid
from typing import NamedTuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, NotFound, ValidationError
from app.modules.analysis.models import (
    Analysis,
    AnalysisAccess,
    AnalysisFragment,
    AnalysisInvitation,
    AnalysisRevision,
    AnalysisVisibility,
)
from app.modules.analysis.repository import AnalysisRepository
from app.modules.analysis.schemas import (
    AnalysisAuthor,
    AnalysisCreate,
    AnalysisFragmentRead,
    AnalysisRead,
    AnalysisRevisionRead,
    AnalysisRevisionSummary,
    AnalysisSummary,
    AnalysisUpdate,
    InvitedMember,
)
from app.modules.analysis.splitter import FragmentLimitExceeded, split_text
from app.modules.users.models import User
from app.modules.workspaces.models import Role
from app.modules.workspaces.repository import WorkspaceRepository
from app.modules.workspaces.service import require_role


class Permissions(NamedTuple):
    can_manage: bool
    can_add_revision: bool


class AnalysisService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = AnalysisRepository(session)

    async def list_analyses(self, user: User, workspace_id: uuid.UUID) -> list[AnalysisSummary]:
        membership = await require_role(self.session, workspace_id, user.id, Role.viewer)
        rows = await self.repo.list_visible(
            workspace_id, user.id, is_admin=membership.role.rank >= Role.admin.rank
        )
        return [self._summary(analysis, number) for analysis, number in rows]

    async def create_analysis(
        self, user: User, workspace_id: uuid.UUID, data: AnalysisCreate
    ) -> AnalysisRead:
        await require_role(self.session, workspace_id, user.id, Role.member)
        analysis = Analysis(
            workspace_id=workspace_id, title=data.title, visibility=data.visibility, created_by=user
        )
        await self.repo.add(analysis)
        await self._replace_invitations(analysis, data.invited_members)
        await self._create_revision(analysis, user, 1, data.text)
        result = await self._detail(analysis, Permissions(True, True))
        await self.session.commit()
        return result

    async def get_analysis(
        self,
        user: User,
        analysis_id: uuid.UUID,
        number: int | None,
        workspace_id: uuid.UUID | None,
    ) -> AnalysisRead:
        analysis, permissions = await self._visible(user, analysis_id, workspace_id=workspace_id)
        return await self._detail(analysis, permissions, number)

    async def add_revision(self, user: User, analysis_id: uuid.UUID, text: str) -> AnalysisRead:
        analysis, permissions = await self._editable(user, analysis_id, lock=True)
        # The analysis row serializes all revision number allocations for this analysis.
        number = await self.repo.latest_number(analysis.id) + 1
        await self._create_revision(analysis, user, number, text)
        result = await self._detail(analysis, permissions)
        await self.session.commit()
        return result

    async def require_extraction_access(
        self, user: User, workspace_id: uuid.UUID, analysis_id: uuid.UUID | None
    ) -> None:
        if analysis_id is None:
            await require_role(self.session, workspace_id, user.id, Role.member)
        else:
            await self._editable(user, analysis_id, workspace_id=workspace_id)

    async def update_analysis(
        self, user: User, analysis_id: uuid.UUID, data: AnalysisUpdate
    ) -> AnalysisRead:
        analysis, permissions = await self._visible(user, analysis_id, lock=True)
        if not permissions.can_manage:
            raise Forbidden("Cannot manage this analysis", "analysis_manage_forbidden")
        if data.title is not None:
            analysis.title = data.title
        if data.visibility is not None:
            analysis.visibility = data.visibility
        if data.invited_members is not None:
            await self._replace_invitations(analysis, data.invited_members)
        result = await self._detail(analysis, permissions)
        await self.session.commit()
        return result

    async def delete_analysis(self, user: User, analysis_id: uuid.UUID) -> None:
        analysis, permissions = await self._visible(user, analysis_id, lock=True)
        if not permissions.can_manage:
            raise Forbidden("Cannot manage this analysis", "analysis_manage_forbidden")
        await self.repo.delete(analysis)
        await self.session.commit()

    async def _editable(
        self,
        user: User,
        analysis_id: uuid.UUID,
        *,
        workspace_id: uuid.UUID | None = None,
        lock: bool = False,
    ) -> tuple[Analysis, Permissions]:
        analysis, permissions = await self._visible(
            user, analysis_id, workspace_id=workspace_id, lock=lock
        )
        if not permissions.can_add_revision:
            raise Forbidden("Cannot add a revision", "analysis_revision_forbidden")
        return analysis, permissions

    async def _visible(
        self,
        user: User,
        analysis_id: uuid.UUID,
        *,
        workspace_id: uuid.UUID | None = None,
        lock: bool = False,
    ) -> tuple[Analysis, Permissions]:
        not_found = NotFound("Analysis not found", "analysis_not_found")
        analysis = await self.repo.get(analysis_id, lock=lock)
        if analysis is None or (workspace_id is not None and analysis.workspace_id != workspace_id):
            raise not_found
        membership = await WorkspaceRepository(self.session).get_membership(
            analysis.workspace_id, user.id
        )
        if membership is None:
            raise not_found
        is_author = analysis.created_by_id == user.id
        is_admin = membership.role.rank >= Role.admin.rank
        can_write = membership.role.rank >= Role.member.rank
        if is_admin or is_author:
            return analysis, Permissions(can_write, can_write)

        access = await self.repo.invitation_access(analysis.id, user.id)
        if access is None and analysis.visibility != AnalysisVisibility.workspace:
            raise not_found
        return analysis, Permissions(False, can_write and access == AnalysisAccess.edit)

    async def _replace_invitations(
        self, analysis: Analysis, invited_members: list[InvitedMember]
    ) -> None:
        user_ids = {member.user_id for member in invited_members}
        if len(user_ids) != len(invited_members):
            raise ValidationError("Duplicate invited member", "analysis_invite_duplicate")
        if user_ids and user_ids != await self.repo.lock_member_ids(
            analysis.workspace_id, user_ids
        ):
            raise ValidationError(
                "Invited users must belong to this workspace", "analysis_invite_not_member"
            )
        await self.repo.replace_invitations(
            analysis.id,
            [
                AnalysisInvitation(
                    analysis_id=analysis.id,
                    workspace_id=analysis.workspace_id,
                    user_id=member.user_id,
                    access=member.access,
                )
                for member in invited_members
            ],
        )

    async def _create_revision(
        self, analysis: Analysis, user: User, number: int, text: str
    ) -> None:
        try:
            fragments = split_text(text)
        except FragmentLimitExceeded as exc:
            raise ValidationError(str(exc), "analysis_fragment_limit") from exc
        revision_id = uuid.uuid4()
        await self.repo.add_revision(
            AnalysisRevision(
                id=revision_id, analysis_id=analysis.id, number=number, text=text, created_by=user
            ),
            [
                AnalysisFragment(
                    revision_id=revision_id,
                    number=index,
                    kind=fragment.kind,
                    section_path=list(fragment.section_path),
                    source_number=fragment.source_number,
                    introduction=fragment.introduction,
                    start_offset=fragment.start,
                    end_offset=fragment.end,
                )
                for index, fragment in enumerate(fragments, 1)
            ],
        )

    @staticmethod
    def _summary(analysis: Analysis, latest_revision: int) -> AnalysisSummary:
        return AnalysisSummary(
            id=analysis.id,
            workspace_id=analysis.workspace_id,
            title=analysis.title,
            visibility=analysis.visibility,
            created_at=analysis.created_at,
            created_by=AnalysisAuthor.model_validate(analysis.created_by),
            latest_revision=latest_revision,
        )

    async def _detail(
        self, analysis: Analysis, permissions: Permissions, number: int | None = None
    ) -> AnalysisRead:
        revisions = await self.repo.revisions(analysis.id)
        latest_number = revisions[0].number
        revision = await self.repo.get_revision(analysis.id, number or latest_number)
        if revision is None:
            raise NotFound("Revision not found", "analysis_revision_not_found")
        fragments = await self.repo.fragments(revision.id)
        invitations = await self.repo.invitations(analysis.id) if permissions.can_manage else []
        return AnalysisRead(
            **self._summary(analysis, latest_number).model_dump(),
            revision=AnalysisRevisionRead(
                **AnalysisRevisionSummary.model_validate(revision).model_dump(),
                text=revision.text,
                fragments=[
                    AnalysisFragmentRead(
                        number=fragment.number,
                        kind=fragment.kind,
                        section_path=fragment.section_path,
                        source_number=fragment.source_number,
                        introduction=fragment.introduction,
                        start_offset=fragment.start_offset,
                        end_offset=fragment.end_offset,
                        text=revision.text[fragment.start_offset : fragment.end_offset],
                    )
                    for fragment in fragments
                ],
            ),
            revisions=[AnalysisRevisionSummary.model_validate(item) for item in revisions],
            invited_members=[InvitedMember.model_validate(member) for member in invitations],
            can_manage=permissions.can_manage,
            can_add_revision=permissions.can_add_revision,
        )
