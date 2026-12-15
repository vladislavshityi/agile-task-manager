import asyncio

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.modules.analysis.models import (
    Analysis,
    AnalysisFragment,
    AnalysisInvitation,
    AnalysisRevision,
)
from app.modules.analysis.schemas import AnalysisCreate
from app.modules.analysis.service import AnalysisService
from app.modules.users.models import User
from app.modules.workspaces.models import Membership, Role, Workspace


def analysis_collection(workspace_id: str) -> str:
    return f"/workspaces/{workspace_id}/analyses"


async def test_analysis_revisions_preserve_text_and_list_only_metadata(client, owner, session):
    collection = analysis_collection(owner.workspace_id)
    original = "1. Назначение\r\nСохранить текст 😀\r\n"
    created = await client.post(
        collection, headers=owner.headers, json={"title": " ТЗ ", "text": original}
    )
    assert created.status_code == 201, created.text
    result = created.json()
    assert result["title"] == "ТЗ"
    assert result["visibility"] == "invited"
    assert result["workspace_id"] == owner.workspace_id
    assert result["created_by"]["id"] == owner.id
    assert result["can_manage"] and result["can_add_revision"]
    assert result["revision"]["number"] == 1
    assert result["revision"]["text"] == original
    assert [(item["number"], item["kind"]) for item in result["revision"]["fragments"]] == [
        (1, "heading"),
        (2, "paragraph"),
    ]
    for item in result["revision"]["fragments"]:
        assert item["text"] == original[item["start_offset"] : item["end_offset"]]

    url = f"/analyses/{result['id']}"
    changed = "2. Требования\n- Показать редакции\n"
    added = await client.post(f"{url}/revisions", headers=owner.headers, json={"text": changed})
    assert added.status_code == 201, added.text
    assert added.json()["revision"]["number"] == 2
    assert added.json()["revision"]["text"] == changed
    assert [item["number"] for item in added.json()["revisions"]] == [2, 1]

    current = await client.get(url, headers=owner.headers)
    assert current.json()["revision"]["text"] == changed
    first = await client.get(url, headers=owner.headers, params={"revision": 1})
    assert first.json()["revision"]["text"] == original
    assert first.json()["revision"]["fragments"] == result["revision"]["fragments"]
    assert (await client.get(url, headers=owner.headers, params={"revision": 3})).status_code == 404
    assert (await client.get(url, headers=owner.headers, params={"revision": 0})).status_code == 422

    listed = await client.get(collection, headers=owner.headers)
    assert listed.status_code == 200
    [item] = listed.json()
    assert item["id"] == result["id"] and item["latest_revision"] == 2
    assert set(item) == {
        "id",
        "workspace_id",
        "title",
        "visibility",
        "created_by",
        "created_at",
        "latest_revision",
    }

    response = await client.delete(url, headers=owner.headers)
    assert response.status_code == 204
    assert (await client.get(url, headers=owner.headers)).status_code == 404
    assert (await client.get(collection, headers=owner.headers)).json() == []
    assert await session.scalar(select(func.count()).select_from(AnalysisRevision)) == 0
    assert await session.scalar(select(func.count()).select_from(AnalysisFragment)) == 0


async def test_analysis_access_uses_actual_workspace_membership(
    client, owner, register_user, add_member
):
    author = await register_user("analysis-author")
    admin = await register_user("analysis-admin")
    editor = await register_user("analysis-editor")
    viewer = await register_user("analysis-viewer")
    outsider = await register_user("analysis-outsider")
    for user, role in [
        (author, Role.member),
        (admin, Role.admin),
        (editor, Role.member),
        (viewer, Role.viewer),
    ]:
        await add_member(owner, user, role)
    collection = analysis_collection(owner.workspace_id)
    source = {"title": "ТЗ", "text": "Полный текст."}

    created = await client.post(collection, headers=author.headers, json=source)
    assert created.status_code == 201
    analysis_id = created.json()["id"]
    url = f"/analyses/{analysis_id}"
    assert (await client.post(collection, headers=viewer.headers, json=source)).status_code == 403
    assert (await client.get(collection, headers=outsider.headers)).status_code == 404
    for user in [editor, viewer]:
        assert (await client.get(collection, headers=user.headers)).json() == []
    for user in [owner, admin, author]:
        [visible] = (await client.get(collection, headers=user.headers)).json()
        assert visible["id"] == analysis_id
        response = await client.get(url, headers=user.headers)
        assert response.status_code == 200 and response.json()["can_manage"]
    for user in [editor, viewer, outsider]:
        assert (await client.get(url, headers=user.headers)).status_code == 404
        assert (
            await client.post(f"{url}/revisions", headers=user.headers, json={"text": "Текст"})
        ).status_code == 404
        assert (
            await client.patch(url, headers=user.headers, json={"title": "ТЗ 2"})
        ).status_code == 404
        assert (await client.delete(url, headers=user.headers)).status_code == 404
    assert (
        await client.get(url, headers=author.headers, params={"workspace_id": author.workspace_id})
    ).status_code == 404

    workspace_view = await client.patch(
        url, headers=admin.headers, json={"title": "Уточнённое ТЗ", "visibility": "workspace"}
    )
    assert workspace_view.json()["title"] == "Уточнённое ТЗ"
    for user in [editor, viewer]:
        [visible] = (await client.get(collection, headers=user.headers)).json()
        assert visible["id"] == analysis_id
        response = await client.get(url, headers=user.headers)
        assert response.status_code == 200
        assert not response.json()["can_manage"] and not response.json()["can_add_revision"]
        assert (
            await client.post(f"{url}/revisions", headers=user.headers, json={"text": "Текст"})
        ).status_code == 403
        assert (
            await client.patch(url, headers=user.headers, json={"title": "ТЗ 2"})
        ).status_code == 403
        assert (await client.delete(url, headers=user.headers)).status_code == 403
    assert (await client.get(url, headers=outsider.headers)).status_code == 404

    invited = await client.patch(
        url,
        headers=author.headers,
        json={
            "visibility": "invited",
            "invited_members": [
                {"user_id": user.id, "access": "edit"} for user in [editor, viewer]
            ],
        },
    )
    assert invited.status_code == 200, invited.text
    assert len(invited.json()["invited_members"]) == 2
    assert (await client.get(url, headers=viewer.headers)).json()["invited_members"] == []
    assert (
        await client.post(f"{url}/revisions", headers=viewer.headers, json={"text": "Текст"})
    ).status_code == 403
    edited = await client.post(
        f"{url}/revisions", headers=editor.headers, json={"text": "Редакция участника"}
    )
    assert edited.status_code == 201
    assert edited.json()["revision"]["created_by"]["id"] == editor.id
    assert not edited.json()["can_manage"]
    assert (
        await client.patch(url, headers=editor.headers, json={"title": "ТЗ 2"})
    ).status_code == 403

    edited = await client.patch(
        url,
        headers=author.headers,
        json={
            "invited_members": [{"user_id": editor.id, "access": "read"}],
        },
    )
    assert edited.status_code == 200
    assert (
        await client.post(f"{url}/revisions", headers=editor.headers, json={"text": "Текст"})
    ).status_code == 403
    assert (await client.get(url, headers=viewer.headers)).status_code == 404

    membership_url = f"/workspaces/{owner.workspace_id}/members"
    assert (
        await client.delete(f"{membership_url}/{editor.id}", headers=owner.headers)
    ).status_code == 204
    await add_member(owner, editor, Role.member)
    assert (await client.get(url, headers=editor.headers)).status_code == 404
    assert (await client.get(url, headers=owner.headers)).json()["invited_members"] == []

    assert (
        await client.patch(
            f"{membership_url}/{author.id}", headers=owner.headers, json={"role": "viewer"}
        )
    ).status_code == 200
    assert (await client.get(url, headers=author.headers)).status_code == 200
    assert (
        await client.post(f"{url}/revisions", headers=author.headers, json={"text": "Текст"})
    ).status_code == 403
    assert (await client.delete(url, headers=author.headers)).status_code == 403
    assert (await client.delete(url, headers=admin.headers)).status_code == 204


async def test_invalid_changes_leave_no_partial_data(
    client, owner, register_user, add_member, session
):
    member = await register_user("analysis-member")
    outsider = await register_user("analysis-other")
    await add_member(owner, member, Role.member)
    collection = analysis_collection(owner.workspace_id)
    for text in ["", " \r\n ", "Текст\0", "x" * 200_001, "- элемент\n" * 2001]:
        response = await client.post(
            collection, headers=owner.headers, json={"title": "ТЗ", "text": text}
        )
        assert response.status_code == 422
    assert (await client.get(collection, headers=owner.headers)).json() == []
    assert await session.scalar(select(func.count()).select_from(AnalysisRevision)) == 0
    assert await session.scalar(select(func.count()).select_from(Analysis)) == 0

    for users in [[outsider], [member, member]]:
        response = await client.post(
            collection,
            headers=owner.headers,
            json={
                "title": "ТЗ",
                "text": "Текст",
                "invited_members": [{"user_id": user.id, "access": "read"} for user in users],
            },
        )
        assert response.status_code == 422
    assert (await client.get(collection, headers=owner.headers)).json() == []
    assert await session.scalar(select(func.count()).select_from(AnalysisInvitation)) == 0

    valid_text = "- элемент\n" * 2000
    created = await client.post(
        collection,
        headers=owner.headers,
        json={
            "title": "ТЗ",
            "text": "😀" * 200_000,
            "invited_members": [{"user_id": member.id, "access": "read"}],
        },
    )
    assert created.status_code == 201
    analysis_id = created.json()["id"]
    url = f"/analyses/{analysis_id}"
    revision = await client.post(
        f"{url}/revisions", headers=owner.headers, json={"text": valid_text}
    )
    assert revision.status_code == 201
    assert len(revision.json()["revision"]["fragments"]) == 2000
    assert (
        await client.post(
            f"{url}/revisions", headers=owner.headers, json={"text": valid_text + "- лишнее"}
        )
    ).status_code == 422
    assert (
        await client.patch(url, headers=owner.headers, json={"text": "Попытка перезаписи"})
    ).status_code == 422
    denied = await client.patch(
        url,
        headers=owner.headers,
        json={
            "title": "Другое ТЗ",
            "invited_members": [{"user_id": outsider.id, "access": "read"}],
        },
    )
    assert denied.status_code == 422
    details = (await client.get(url, headers=owner.headers)).json()
    assert details["title"] == "ТЗ"
    assert details["invited_members"] == [{"user_id": member.id, "access": "read"}]
    assert details["latest_revision"] == 2


@pytest.mark.asyncio
async def test_parallel_revisions_get_distinct_numbers(engine):
    make_session = async_sessionmaker(engine, expire_on_commit=False)
    async with make_session() as session:
        user = User(email="analysis-race@example.com", full_name="Race", password_hash="test")
        workspace = Workspace(name="Race")
        session.add_all([user, workspace])
        await session.flush()
        session.add(Membership(workspace_id=workspace.id, user_id=user.id, role=Role.owner))
        await session.commit()
        result = await AnalysisService(session).create_analysis(
            user, workspace.id, AnalysisCreate(title="ТЗ", text="Исходный текст")
        )
        user_id, workspace_id, analysis_id = user.id, workspace.id, result.id

    async def add_revision(text: str) -> int:
        async with make_session() as session:
            user = await session.get_one(User, user_id)
            return (
                await AnalysisService(session).add_revision(user, analysis_id, text)
            ).revision.number

    try:
        numbers = await asyncio.wait_for(
            asyncio.gather(
                add_revision("Первая параллельная"), add_revision("Вторая параллельная")
            ),
            timeout=10,
        )
        assert sorted(numbers) == [2, 3]
        async with make_session() as session:
            revisions = await session.scalars(
                select(AnalysisRevision.text).where(AnalysisRevision.analysis_id == analysis_id)
            )
            assert set(revisions) == {
                "Исходный текст",
                "Первая параллельная",
                "Вторая параллельная",
            }
    finally:
        async with make_session() as session:
            await session.execute(delete(Workspace).where(Workspace.id == workspace_id))
            await session.execute(delete(User).where(User.id == user_id))
            await session.commit()
