import re

import pytest

from app.modules.analysis.models import FragmentKind
from app.modules.analysis.splitter import FragmentLimitExceeded, split_text


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "1. Назначение\nСистема должна сохранить текст.\nСистема должна принять ответ.\n"
            "1.1 Требования\n4.1.2 Система должна сохранить редакцию.\n"
            "2. Состав файла\nФайл содержит:\n- дату\n- сумму\n"
            "3. Ограничения\nДоступ имеет только менеджер.\n4. Права доступа",
            [
                ("heading", "1. Назначение", ("1. Назначение",), "1"),
                ("paragraph", "Система должна сохранить текст.", ("1. Назначение",), None),
                ("paragraph", "Система должна принять ответ.", ("1. Назначение",), None),
                ("heading", "1.1 Требования", ("1. Назначение", "1.1 Требования"), "1.1"),
                (
                    "numbered",
                    "4.1.2 Система должна сохранить редакцию.",
                    ("1. Назначение", "1.1 Требования"),
                    "4.1.2",
                ),
                ("heading", "2. Состав файла", ("2. Состав файла",), "2"),
                ("bullet", "- дату", ("2. Состав файла",), None),
                ("bullet", "- сумму", ("2. Состав файла",), None),
                ("heading", "3. Ограничения", ("3. Ограничения",), "3"),
                ("paragraph", "Доступ имеет только менеджер.", ("3. Ограничения",), None),
                ("heading", "4. Права доступа", ("4. Права доступа",), "4"),
            ],
        ),
        (
            "# Кабинет ###\n## Оплата\nОбработка выполняется\n  после подтверждения.\n\n"
            "Заказ\n-----\n1) Создать форму\n2) Добавить поля\n\n"
            "**Доставка**\nСДЕЛКИ\n• Курьер\n",
            [
                ("heading", "# Кабинет ###", ("Кабинет",), None),
                ("heading", "## Оплата", ("Кабинет", "Оплата"), None),
                (
                    "paragraph",
                    "Обработка выполняется\n  после подтверждения.",
                    ("Кабинет", "Оплата"),
                    None,
                ),
                ("heading", "Заказ\n-----", ("Кабинет", "Заказ"), None),
                ("numbered", "1) Создать форму", ("Кабинет", "Заказ"), "1"),
                ("numbered", "2) Добавить поля", ("Кабинет", "Заказ"), "2"),
                ("heading", "**Доставка**", ("Доставка",), None),
                ("heading", "СДЕЛКИ", ("СДЕЛКИ",), None),
                ("bullet", "• Курьер", ("СДЕЛКИ",), None),
            ],
        ),
        (
            "Раздел 1. Введение\nРаздел 2. Интеграции\nII. Архитектура\n"
            "Приложение Б. Список сокращений\n2024 год завершился\n"
            "100 пользователей должны иметь доступ.",
            [
                ("heading", "Раздел 1. Введение", ("Раздел 1. Введение",), "1"),
                ("heading", "Раздел 2. Интеграции", ("Раздел 2. Интеграции",), "2"),
                ("heading", "II. Архитектура", ("II. Архитектура",), "II"),
                (
                    "heading",
                    "Приложение Б. Список сокращений",
                    ("Приложение Б. Список сокращений",),
                    "Б",
                ),
                (
                    "paragraph",
                    "2024 год завершился\n100 пользователей должны иметь доступ.",
                    ("Приложение Б. Список сокращений",),
                    None,
                ),
            ],
        ),
    ],
)
def test_distinguishes_headings_paragraphs_and_list_items(source, expected):
    fragments = split_text(source)
    assert [
        (
            fragment.kind,
            source[fragment.start : fragment.end],
            fragment.section_path,
            fragment.source_number,
        )
        for fragment in fragments
    ] == expected


def test_crlf_unicode_repeated_items_and_introductions_keep_exact_offsets():
    source = "  ВВЕДЕНИЕ\r\nСписок 😀 содержит:\r\n\r\n- ёж 😀\r\n- ёж 😀\r\n\r\nВопрос:\r\n"
    heading, first, second, paragraph = split_text(source)
    assert source[heading.start : heading.end] == "ВВЕДЕНИЕ"
    assert first.introduction == "Список 😀 содержит:"
    assert second.introduction is None
    assert first.start == source.index("- ёж 😀")
    assert second.start == source.rindex("- ёж 😀")
    assert [source[fragment.start : fragment.end] for fragment in (first, second, paragraph)] == [
        "- ёж 😀",
        "- ёж 😀",
        "Вопрос:",
    ]


def test_long_paragraph_splits_near_sentence_and_word_boundaries():
    with_sentences = " ".join(["слово " * 32 + "конец."] * 16)
    without_sentences = " ".join(["слово" + str(i) for i in range(400)])
    for text in (with_sentences, without_sentences):
        fragments = split_text(text)
        chunks = [text[fragment.start : fragment.end] for fragment in fragments]
        assert len(chunks) > 2
        assert all(fragment.kind == FragmentKind.paragraph for fragment in fragments)
        assert max(map(len, chunks)) <= 1200
        assert re.findall(r"\S+", " ".join(chunks)) == re.findall(r"\S+", text)
        if text == with_sentences:
            assert all(chunk.endswith(".") for chunk in chunks)


def test_path_is_bounded_and_full_heading_is_kept():
    source = (
        "# "
        + "А" * 2500
        + "\n"
        + "\n".join(".".join(["1"] * level) + " Заголовок" for level in range(2, 14))
    )
    fragments = split_text(source)
    assert source[fragments[0].start : fragments[0].end] == "# " + "А" * 2500
    assert len(fragments[0].section_path[0]) <= 160
    assert all(len(fragment.section_path) <= 8 for fragment in fragments)


def test_fragment_limit():
    assert len(split_text("- пункт\n" * 2000)) == 2000
    with pytest.raises(FragmentLimitExceeded, match="2000"):
        split_text("- пункт\n" * 2001)
