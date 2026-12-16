import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.core.schemas import ORMModel
from app.modules.analysis.models import AnalysisAccess, AnalysisVisibility, FragmentKind

MAX_TEXT_LENGTH = 200_000


def _validate_text(value: str) -> str:
    if not value.strip() or "\0" in value:
        raise ValueError("Text must contain visible characters and cannot contain NUL")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Text contains an invalid Unicode character") from exc
    return value


Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(_validate_text),
]
RevisionText = Annotated[
    str, StringConstraints(min_length=1, max_length=MAX_TEXT_LENGTH), AfterValidator(_validate_text)
]


class InvitedMember(ORMModel):
    user_id: uuid.UUID
    access: AnalysisAccess


class AnalysisRevisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: RevisionText


AnalysisFileFormat = Literal["txt", "md", "markdown", "docx", "pdf"]


class AnalysisExtractedText(BaseModel):
    text: RevisionText


class AnalysisCreate(AnalysisRevisionCreate):
    title: Title
    visibility: AnalysisVisibility = AnalysisVisibility.invited
    invited_members: list[InvitedMember] = Field(default_factory=list)


class AnalysisUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    visibility: AnalysisVisibility | None = None
    invited_members: list[InvitedMember] | None = None


class AnalysisAuthor(ORMModel):
    id: uuid.UUID
    full_name: str


class AnalysisSummary(ORMModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    title: str
    visibility: AnalysisVisibility
    created_by: AnalysisAuthor
    created_at: datetime
    latest_revision: int


class AnalysisRevisionSummary(ORMModel):
    number: int
    created_by: AnalysisAuthor
    created_at: datetime


class AnalysisFragmentRead(ORMModel):
    number: int
    kind: FragmentKind
    section_path: list[str]
    source_number: str | None
    introduction: str | None
    start_offset: int
    end_offset: int
    text: str


class AnalysisRevisionRead(AnalysisRevisionSummary):
    text: str
    fragments: list[AnalysisFragmentRead]


class AnalysisRead(AnalysisSummary):
    revision: AnalysisRevisionRead
    revisions: list[AnalysisRevisionSummary]
    invited_members: list[InvitedMember]
    can_manage: bool
    can_add_revision: bool
