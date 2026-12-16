"""Requirement analyses and revisions.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "analyses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("visibility", sa.String(16), server_default="invited", nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "workspace_id", name="uq_analyses_id_workspace"),
        sa.CheckConstraint("visibility IN ('invited', 'workspace')", name="ck_analyses_visibility"),
    )
    op.create_index("ix_analyses_workspace_id", "analyses", ["workspace_id"])

    op.create_table(
        "analysis_invitations",
        sa.Column("analysis_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("access", sa.String(16), nullable=False),
        sa.ForeignKeyConstraint(
            ["analysis_id", "workspace_id"],
            ["analyses.id", "analyses.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("analysis_id", "user_id"),
        sa.CheckConstraint("access IN ('read', 'edit')", name="ck_analysis_invitations_access"),
    )
    op.create_index(
        "ix_analysis_invitations_workspace_user",
        "analysis_invitations",
        ["workspace_id", "user_id"],
    )

    op.create_table(
        "analysis_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("analysis_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["analysis_id"], ["analyses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("analysis_id", "number", name="uq_analysis_revisions_analysis_number"),
        sa.CheckConstraint("number > 0", name="ck_analysis_revisions_number"),
    )

    op.create_table(
        "analysis_fragments",
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("section_path", sa.JSON(), nullable=False),
        sa.Column("source_number", sa.Text(), nullable=True),
        sa.Column("introduction", sa.Text(), nullable=True),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["revision_id"], ["analysis_revisions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("revision_id", "number"),
        sa.CheckConstraint(
            "number > 0 AND start_offset >= 0 AND end_offset > start_offset",
            name="ck_analysis_fragments_bounds",
        ),
        sa.CheckConstraint(
            "kind IN ('heading', 'paragraph', 'bullet', 'numbered')",
            name="ck_analysis_fragments_kind",
        ),
    )


def downgrade() -> None:
    op.drop_table("analysis_fragments")
    op.drop_table("analysis_revisions")
    op.drop_table("analysis_invitations")
    op.drop_table("analyses")
