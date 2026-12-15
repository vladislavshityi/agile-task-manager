import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.core.deps import CurrentUser, SessionDep
from app.modules.analysis.schemas import (
    AnalysisCreate,
    AnalysisRead,
    AnalysisRevisionCreate,
    AnalysisSummary,
    AnalysisUpdate,
)
from app.modules.analysis.service import AnalysisService

router = APIRouter(tags=["analysis"])


@router.get("/workspaces/{workspace_id}/analyses")
async def list_analyses(
    workspace_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> list[AnalysisSummary]:
    return await AnalysisService(session).list_analyses(user, workspace_id)


@router.post("/workspaces/{workspace_id}/analyses", status_code=status.HTTP_201_CREATED)
async def create_analysis(
    workspace_id: uuid.UUID, data: AnalysisCreate, user: CurrentUser, session: SessionDep
) -> AnalysisRead:
    return await AnalysisService(session).create_analysis(user, workspace_id, data)


@router.get("/analyses/{analysis_id}")
async def get_analysis(
    analysis_id: uuid.UUID,
    user: CurrentUser,
    session: SessionDep,
    revision: Annotated[int | None, Query(ge=1, le=2_147_483_647)] = None,
    workspace_id: uuid.UUID | None = None,
) -> AnalysisRead:
    return await AnalysisService(session).get_analysis(user, analysis_id, revision, workspace_id)


@router.post("/analyses/{analysis_id}/revisions", status_code=status.HTTP_201_CREATED)
async def add_revision(
    analysis_id: uuid.UUID, data: AnalysisRevisionCreate, user: CurrentUser, session: SessionDep
) -> AnalysisRead:
    return await AnalysisService(session).add_revision(user, analysis_id, data.text)


@router.patch("/analyses/{analysis_id}")
async def update_analysis(
    analysis_id: uuid.UUID, data: AnalysisUpdate, user: CurrentUser, session: SessionDep
) -> AnalysisRead:
    return await AnalysisService(session).update_analysis(user, analysis_id, data)


@router.delete("/analyses/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_analysis(
    analysis_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> Response:
    await AnalysisService(session).delete_analysis(user, analysis_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
