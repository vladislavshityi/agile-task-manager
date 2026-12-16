import uuid
from enum import StrEnum

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, CreatedAt, UuidPk, str_enum
from app.modules.users.models import User


class AnalysisVisibility(StrEnum):
    invited = "invited"
    workspace = "workspace"


class AnalysisAccess(StrEnum):
    read = "read"
    edit = "edit"


class FragmentKind(StrEnum):
    heading = "heading"
    paragraph = "paragraph"
    bullet = "bullet"
    numbered = "numbered"


class Analysis(Base):
    __tablename__ = "analyses"
    __table_args__ = (
        UniqueConstraint("id", "workspace_id", name="uq_analyses_id_workspace"),
        CheckConstraint("visibility IN ('invited', 'workspace')", name="ck_analyses_visibility"),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    visibility: Mapped[AnalysisVisibility] = mapped_column(
        str_enum(AnalysisVisibility), server_default=AnalysisVisibility.invited
    )
    created_by_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[CreatedAt]

    created_by: Mapped[User] = relationship(lazy="raise")


class AnalysisInvitation(Base):
    __tablename__ = "analysis_invitations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["analysis_id", "workspace_id"],
            ["analyses.id", "analyses.workspace_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("access IN ('read', 'edit')", name="ck_analysis_invitations_access"),
        Index("ix_analysis_invitations_workspace_user", "workspace_id", "user_id"),
    )

    analysis_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    access: Mapped[AnalysisAccess] = mapped_column(str_enum(AnalysisAccess))


class AnalysisRevision(Base):
    __tablename__ = "analysis_revisions"
    __table_args__ = (
        UniqueConstraint("analysis_id", "number", name="uq_analysis_revisions_analysis_number"),
        CheckConstraint("number > 0", name="ck_analysis_revisions_number"),
    )

    id: Mapped[UuidPk]
    analysis_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"))
    number: Mapped[int]
    text: Mapped[str] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[CreatedAt]

    created_by: Mapped[User] = relationship(lazy="raise")


class AnalysisFragment(Base):
    __tablename__ = "analysis_fragments"
    __table_args__ = (
        CheckConstraint(
            "number > 0 AND start_offset >= 0 AND end_offset > start_offset",
            name="ck_analysis_fragments_bounds",
        ),
        CheckConstraint(
            "kind IN ('heading', 'paragraph', 'bullet', 'numbered')",
            name="ck_analysis_fragments_kind",
        ),
    )

    revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("analysis_revisions.id", ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[FragmentKind] = mapped_column(str_enum(FragmentKind))
    section_path: Mapped[list[str]] = mapped_column(JSON)
    source_number: Mapped[str | None] = mapped_column(Text)
    introduction: Mapped[str | None] = mapped_column(Text)
    start_offset: Mapped[int]
    end_offset: Mapped[int]
