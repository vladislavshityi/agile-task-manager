from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from app.modules.workspaces.models import Role

_HEAD = {"Content-Type": "application/octet-stream"}
_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _collection(account):
    return f"/workspaces/{account.workspace_id}/analyses"


async def _extract(client, account, format, body, analysis_id=None, *, workspace=None):
    query = {"format": format}
    if analysis_id is not None:
        query["analysis_id"] = analysis_id
    return await client.post(
        f"{_collection(workspace or account)}/extract-text",
        params=query,
        headers={**account.headers, **_HEAD},
        content=body,
    )


def _docx(body, styles="", numbering=""):
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/word/document.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{_WORD}"><w:body>{body}</w:body></w:document>',
        )
        if styles:
            archive.writestr("word/styles.xml", f'<w:styles xmlns:w="{_WORD}">{styles}</w:styles>')
        if numbering:
            archive.writestr(
                "word/numbering.xml", f'<w:numbering xmlns:w="{_WORD}">{numbering}</w:numbering>'
            )
    return buffer.getvalue()


def _paragraph(text, properties=""):
    return f"<w:p>{properties}<w:r><w:t>{escape(text)}</w:t></w:r></w:p>"


def _cell(text="", properties=""):
    return f"<w:tc><w:tcPr>{properties}</w:tcPr>{_paragraph(text)}</w:tc>"


def _pdf(*pages, encrypted=False):
    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(350, 350)
        resources = DictionaryObject()
        content = DecodedStreamObject()
        if text is not None:
            resources[NameObject("/Font")] = DictionaryObject(
                {
                    NameObject("/F1"): DictionaryObject(
                        {
                            NameObject("/Type"): NameObject("/Font"),
                            NameObject("/Subtype"): NameObject("/Type1"),
                            NameObject("/BaseFont"): NameObject("/Helvetica"),
                        }
                    ),
                }
            )
            content.set_data(f"BT /F1 14 Tf 50 100 Td ({text}) Tj ET".encode())
        else:
            image = DecodedStreamObject()
            image.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Image"),
                    NameObject("/Width"): NumberObject(1),
                    NameObject("/Height"): NumberObject(1),
                    NameObject("/ColorSpace"): NameObject("/DeviceGray"),
                    NameObject("/BitsPerComponent"): NumberObject(8),
                }
            )
            image.set_data(b"\xff")
            resources[NameObject("/XObject")] = DictionaryObject(
                {
                    NameObject("/Photo"): writer._add_object(image),
                }
            )
            content.set_data(b"q 50 0 0 50 20 20 cm /Photo Do Q")
        page[NameObject("/Resources")] = resources
        page.replace_contents(content)
    if encrypted:
        writer.encrypt("protected")
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


@pytest.mark.parametrize(
    ("format", "text"),
    [
        ("txt", "Первая строка\r\nВторая строка 😀\n "),
        ("md", "# Назначение\n\n- Показать редакции\n"),
        ("markdown", "## Приложение\n\n- Выгрузить данные\n"),
    ],
)
async def test_extract_plain_text_preserves_text_but_removes_bom(client, owner, format, text):
    response = await _extract(client, owner, format, text.encode("utf-8-sig"))
    assert response.status_code == 200, response.text
    assert response.json() == {"text": text}
    assert (await client.get(_collection(owner), headers=owner.headers)).json() == []


async def test_extract_docx_preserves_block_order_and_table_rows(client, owner):
    heading = '<w:pPr><w:pStyle w:val="Heading2"/></w:pPr>'
    styles = (
        '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/></w:style>'
    )
    list_properties = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
    numbering = (
        '<w:abstractNum w:abstractNumId="2"><w:lvl w:ilvl="0"><w:start w:val="3"/>'
        '<w:numFmt w:val="decimal"/></w:lvl></w:abstractNum>'
        '<w:num w:numId="1"><w:abstractNumId w:val="2"/></w:num>'
    )
    body = (
        _paragraph("Поля заказа", heading)
        + '<w:tbl><w:tblPr><w:tblLook w:firstRow="1"/></w:tblPr><w:tr>'
        + _cell("Раздел")
        + _cell("Поля", '<w:gridSpan w:val="2"/>')
        + "</w:tr><w:tr>"
        + _cell("CSV", '<w:vMerge w:val="restart"/>')
        + _cell("Дата")
        + _cell("Сумма")
        + "</w:tr><w:tr>"
        + _cell(properties="<w:vMerge/>")
        + _cell("Валюта", '<w:gridSpan w:val="2"/>')
        + "</w:tr></w:tbl>"
        + _paragraph("Выбрать диапазон.", list_properties)
        + _paragraph("Проверить даты.", list_properties)
        + _paragraph("Конец документа.")
    )
    response = await _extract(client, owner, "docx", _docx(body, styles, numbering))
    assert response.status_code == 200, response.text
    text = response.json()["text"]
    assert text == (
        "## Поля заказа\n\n- Раздел | Поля\n- Раздел: CSV | Поля: Дата | Поля: Сумма\n"
        "- Раздел: CSV | Поля: Валюта\n\n3) Выбрать диапазон.\n\n4) Проверить даты.\n\n"
        "Конец документа."
    )
    revision = await client.post(
        _collection(owner), headers=owner.headers, json={"title": "Поля заказа", "text": text}
    )
    assert revision.status_code == 201, revision.text
    rows = [
        item["text"]
        for item in revision.json()["revision"]["fragments"]
        if item["kind"] == "bullet"
    ]
    assert rows == [
        "- Раздел | Поля",
        "- Раздел: CSV | Поля: Дата | Поля: Сумма",
        "- Раздел: CSV | Поля: Валюта",
    ]


async def test_extract_and_create_analysis_from_unformatted_word_letter(client, owner):
    paragraphs = (
        "Период берём по дате заказа, обе даты включительно. Если выбрать с 30 ноября по "
        "30 ноября, мне нужны все заказы за эти сутки, в том числе оформленные в 23:59. "
        "Дату оплаты сюда не привязываем. Заказ могли оплатить уже в декабре.",
        "Файл нужен в CSV, чтобы у Лены он сразу открывался в Excel по колонкам. В файле из "
        "банка поля разделены запятыми, попробуйте сделать так же. В номере вроде 000047 "
        "надо сохранить нули в начале. И посмотрите, пожалуйста, что получится с покупателем "
        "ООО «Море, Сервис». На таком названии у нас в прошлый раз сумма уехала в соседний "
        "столбец.",
        "И ещё про доступ. Выгружать заказы может только менеджер. Оператору список заказов "
        "по работе нужен, его оставляем как есть. Проверим под учётной записью оператора, "
        "что и по прямой ссылке получить файл не получится.",
    )
    source = "\n\n".join(paragraphs)
    document = _docx("".join(_paragraph(text) for text in paragraphs))
    preview = await _extract(client, owner, "docx", document)
    assert preview.status_code == 200 and preview.json()["text"] == source
    assert (await client.get(_collection(owner), headers=owner.headers)).json() == []

    created = await client.post(
        _collection(owner),
        headers=owner.headers,
        json={"title": "Выгрузка заказов для сверки", **preview.json()},
    )
    assert created.status_code == 201, created.text
    revision = created.json()["revision"]
    assert revision["text"] == source
    fragments = revision["fragments"]
    assert fragments and all(fragment["kind"] == "paragraph" for fragment in fragments)
    for fragment in fragments:
        assert fragment["text"] == source[fragment["start_offset"] : fragment["end_offset"]]
    for phrase in (
        "Период берём по дате заказа, обе даты включительно.",
        "В номере вроде 000047 надо сохранить нули в начале.",
        "ООО «Море, Сервис»",
        "Выгружать заказы может только менеджер.",
    ):
        assert any(phrase in fragment["text"] for fragment in fragments)


async def test_extract_pdf_uses_text_layer_in_page_order(client, owner):
    response = await _extract(client, owner, "pdf", _pdf("First page", None, "Third page"))
    assert response.status_code == 200, response.text
    assert response.json() == {"text": "First page\n\nThird page"}


async def test_extract_checks_file_text_and_fragment_limits(client, owner):
    boundary = "ы".encode() * 100_000
    response = await _extract(client, owner, "txt", boundary)
    assert response.status_code == 200, response.text[:200]
    assert response.json()["text"].encode() == boundary

    async def oversized_stream():
        yield boundary
        yield b"x"
        pytest.fail("The server kept reading after the byte limit")

    response = await _extract(client, owner, "txt", oversized_stream())
    assert response.status_code == 422 and response.json()["code"] == "analysis_file_limit"

    exact_text = "😀" * 200_000
    response = await _extract(client, owner, "docx", _docx(_paragraph(exact_text)))
    assert response.status_code == 200 and response.json()["text"] == exact_text
    response = await _extract(client, owner, "docx", _docx(_paragraph(exact_text + "😀")))
    assert response.status_code == 422 and response.json()["code"] == "analysis_text_limit"

    exact_list = "- пункт\n" * 2000
    response = await _extract(client, owner, "md", exact_list.encode())
    assert response.status_code == 200 and response.json()["text"] == exact_list
    response = await _extract(client, owner, "md", (exact_list + "- пункт").encode())
    assert response.status_code == 422 and response.json()["code"] == "analysis_fragment_limit"


async def test_extract_rejects_empty_damaged_wrong_and_protected_files(client, owner):
    examples = [
        ("txt", b"", "analysis_file_empty"),
        ("md", b"\xef\xbb\xbf\t\r\n ", "analysis_file_empty"),
        ("docx", _docx(_paragraph(" ")), "analysis_file_empty"),
        ("docx", b"PK broken archive", "analysis_file_invalid"),
        (
            "docx",
            _docx(_paragraph("")).replace(b"word/document.xml", b"word/worksheet.xx"),
            "analysis_file_invalid",
        ),
        ("pdf", b"%PDF-1.6\ninvalid", "analysis_file_invalid"),
        ("pdf", _pdf(None), "analysis_file_pdf_no_text"),
        ("pdf", _pdf("protected", encrypted=True), "analysis_file_pdf_encrypted"),
        ("txt", _pdf("wrong format"), "analysis_file_invalid"),
        ("txt", b"\x00\x01foobar", "analysis_file_invalid"),
        ("md", b"\xff\xfe\xff", "analysis_file_invalid"),
    ]
    for format, raw, code in examples:
        response = await _extract(client, owner, format, raw)
        assert response.status_code == 422 and response.json()["code"] == code, response.text

    response = await client.post(
        f"{_collection(owner)}/extract-text",
        params={"format": "txt"},
        headers=owner.headers,
        json={"text": "wrong content type"},
    )
    assert response.status_code == 422 and response.json()["code"] == "analysis_file_type"


async def test_extract_permissions_without_reading_body_and_explicit_revision_save(
    client, owner, register_user, add_member
):
    viewer = await register_user("analysis-file-viewer")
    editor = await register_user("analysis-file-editor")
    reader = await register_user("analysis-file-reader")
    outsider = await register_user("analysis-file-outsider")
    await add_member(owner, viewer, Role.viewer)
    await add_member(owner, editor, Role.member)
    await add_member(owner, reader, Role.member)

    created = await client.post(
        _collection(owner),
        headers=owner.headers,
        json={
            "title": "ТЗ",
            "text": "Первая редакция",
            "invited_members": [
                {"user_id": viewer.id, "access": "edit"},
                {"user_id": editor.id, "access": "edit"},
                {"user_id": reader.id, "access": "read"},
            ],
        },
    )
    assert created.status_code == 201, created.text
    analysis_id = created.json()["id"]

    async def forbidden_body():
        pytest.fail("Access check read the body")
        yield b""

    for user, aid, workspace, status, code in [
        (viewer, None, owner, 403, "insufficient_role"),
        (viewer, analysis_id, owner, 403, "analysis_revision_forbidden"),
        (reader, analysis_id, owner, 403, "analysis_revision_forbidden"),
        (outsider, None, owner, 404, "workspace_not_found"),
        (outsider, analysis_id, owner, 404, "analysis_not_found"),
        (editor, analysis_id, editor, 404, "analysis_not_found"),
    ]:
        response = await _extract(client, user, "docx", forbidden_body(), aid, workspace=workspace)
        assert response.status_code == status and response.json()["code"] == code, response.text

    phrase = "Редакция участника"
    preview = await _extract(client, editor, "txt", phrase.encode(), workspace=owner)
    assert preview.status_code == 200 and preview.json()["text"] == phrase
    listed = (await client.get(_collection(owner), headers=owner.headers)).json()
    assert [item["id"] for item in listed] == [analysis_id]

    preview = await _extract(client, editor, "txt", phrase.encode(), analysis_id, workspace=owner)
    assert preview.status_code == 200 and preview.json()["text"] == phrase
    read = await client.get(f"/analyses/{analysis_id}", headers=editor.headers)
    assert read.json()["latest_revision"] == 1
    saved = await client.post(
        f"/analyses/{analysis_id}/revisions", headers=editor.headers, json=preview.json()
    )
    assert saved.status_code == 201, saved.text
    assert saved.json()["latest_revision"] == 2
    assert saved.json()["revision"]["text"] == phrase
