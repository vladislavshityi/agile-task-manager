import re
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass

from app.modules.analysis.models import FragmentKind

MAX_FRAGMENTS = 2_000
TARGET_LENGTH = 1_200
MAX_HEADING_DEPTH = 8
MAX_HEADING_TITLE = 160

_ATX = re.compile(r"(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?$")
_SETEXT = re.compile(r"(?:=+|-{2,})$")
_BOLD = re.compile(r"\*\*(\S.*?\S|\S)\*\*$")
_NUMBERED = re.compile(r"(\d+(?:\.\d+)*)([.)])?[ \t]+(.+)")
_NAMED_SECTION = re.compile(
    r"(?:раздел|глава|приложение)[ \t]+(\d{1,2}|[A-ZА-ЯЁ])(?:[.:])?(?:[ \t]+(.+))?",
    re.IGNORECASE,
)
_ROMAN_SECTION = re.compile(r"([IVXLCDM]{1,10})\.[ \t]+(.+)")
_BULLET = re.compile(r"[-+*•–—][ \t]+\S")
_REQUIREMENT = re.compile(
    r"\b(?:долж\w*|необход\w*|следует|требуется|может|могут|"
    r"создать|добавить|выбрать|ввести|нажать|показать|удалить|"
    r"обеспечить|реализовать|предоставить|shall|must|should)\b",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"""[.!?…][»"'”)]*(?=\s)""")
_WHITESPACE = re.compile(r"\s+")


class FragmentLimitExceeded(ValueError):
    def __init__(self) -> None:
        super().__init__(f"Text exceeds the limit of {MAX_FRAGMENTS} fragments")


@dataclass(frozen=True)
class Fragment:
    kind: FragmentKind
    start: int
    end: int
    section_path: tuple[str, ...]
    source_number: str | None = None
    introduction: str | None = None


@dataclass(frozen=True)
class _Line:
    text: str
    start: int
    end: int
    indent: int


@dataclass(frozen=True)
class _Heading:
    title: str
    level: int
    source_number: str | None = None


def _lines(text: str) -> list[_Line]:
    result: list[_Line] = []
    offset = 0
    for raw in text.splitlines(keepends=True):
        body = raw.strip()
        indent = len(raw) - len(raw.lstrip()) if body else 0
        start = offset + indent
        result.append(_Line(body, start, start + len(body), indent))
        offset += len(raw)
    return result


def _numbered(line: str) -> re.Match[str] | None:
    match = _NUMBERED.fullmatch(line)
    if match is None or (match[2] is None and "." not in match[1]):
        return None
    return match


def _heading(
    line: _Line, following: _Line | None, after_intro: bool, in_list: bool
) -> tuple[_Heading | None, int]:
    if match := _ATX.fullmatch(line.text):
        return _explicit_heading(match[2], len(match[1])), 1
    if following and _SETEXT.fullmatch(following.text):
        return _explicit_heading(line.text, 1 if following.text.startswith("=") else 2), 2
    if match := _BOLD.fullmatch(line.text):
        return _explicit_heading(match[1], 1), 1
    named = _NAMED_SECTION.fullmatch(line.text) or _ROMAN_SECTION.fullmatch(line.text)
    if named and (named[2] is None or _looks_like_heading(named[2])):
        return _explicit_heading(line.text, 1, named[1]), 1

    match = _numbered(line.text)
    if match:
        number, marker, title = match.groups()
        levels = number.split(".")
        next_number = _numbered(following.text) if following else None
        next_list_item = (
            next_number is not None
            and next_number[1].count(".") == number.count(".")
            and not _looks_like_heading(next_number[3])
        )
        starts_section_after_list = (
            following is not None
            and bool(following.text)
            and following.text[0].isupper()
            and following.indent <= line.indent
        )
        if (
            not after_intro
            and (not in_list or starts_section_after_list)
            and not next_list_item
            and marker != ")"
            and line.indent < 4
            and all(len(part) <= 2 for part in levels)
            and _looks_like_heading(title)
        ):
            return _explicit_heading(line.text, len(levels), number), 1
    elif line.text.isupper() and len(line.text) >= 2 and _looks_like_heading(line.text):
        return _explicit_heading(line.text, 1), 1
    return None, 1


def _explicit_heading(title: str, level: int, number: str | None = None) -> _Heading:
    match = _numbered(title)
    if len(title) > MAX_HEADING_TITLE:
        title = title[: MAX_HEADING_TITLE - 1].rstrip() + "…"
    return _Heading(title, min(level, MAX_HEADING_DEPTH), number or (match[1] if match else None))


def _looks_like_heading(title: str) -> bool:
    return (
        len(title) <= 120
        and len(title.split()) <= 12
        and title[0].isupper()
        and title[-1] not in ".!?…:;,"
        and not _REQUIREMENT.search(title)
    )


def _ranges(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    if end - start <= TARGET_LENGTH:
        yield start, end
        return

    # Prefer a complete sentence when it fills at least half the target length.
    sentences = [match.end() for match in _SENTENCE_END.finditer(text, start, end)]
    spaces = [match.start() for match in _WHITESPACE.finditer(text, start, end)]
    while end - start > TARGET_LENGTH:
        target = start + TARGET_LENGTH
        sentence = bisect_right(sentences, target) - 1
        space = bisect_right(spaces, target)
        if sentence >= 0 and sentences[sentence] >= start + TARGET_LENGTH // 2:
            cut = sentences[sentence]
        elif space > 0 and spaces[space - 1] > start:
            cut = spaces[space - 1]
        else:
            cut = spaces[space] if space < len(spaces) else end
        yield start, cut
        start = cut
        while start < end and text[start].isspace():
            start += 1
    if start < end:
        yield start, end


def split_text(text: str) -> list[Fragment]:
    fragments: list[Fragment] = []
    path: list[_Heading] = []
    lines = _lines(text)
    block: Fragment | None = None
    introduction: Fragment | None = None

    def emit(fragment: Fragment) -> None:
        ranges = (
            [(fragment.start, fragment.end)]
            if fragment.kind == FragmentKind.heading
            else _ranges(text, fragment.start, fragment.end)
        )
        for index, (start, end) in enumerate(ranges):
            if len(fragments) == MAX_FRAGMENTS:
                raise FragmentLimitExceeded
            fragments.append(
                Fragment(
                    fragment.kind,
                    start,
                    end,
                    fragment.section_path,
                    fragment.source_number,
                    fragment.introduction if index == 0 else None,
                )
            )

    def end_block() -> None:
        nonlocal block
        if block:
            emit(block)
            block = None

    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.text:
            if block and block.kind == FragmentKind.paragraph and text[block.end - 1] == ":":
                introduction, block = block, None
            else:
                end_block()
            index += 1
            continue

        following = lines[index + 1] if index + 1 < len(lines) else None
        numbered = _numbered(line.text)
        bullet = bool(_BULLET.match(line.text))
        after_colon = (
            block is not None
            and block.kind == FragmentKind.paragraph
            and text[block.end - 1] == ":"
        )
        in_list = block is not None and block.kind != FragmentKind.paragraph
        heading, consumed = _heading(
            line, following, introduction is not None or after_colon, in_list
        )
        index += consumed

        if heading:
            if introduction:
                emit(introduction)
                introduction = None
            end_block()
            while path and path[-1].level >= heading.level:
                path.pop()
            path.append(heading)
            heading_end = following.end if consumed == 2 and following else line.end
            emit(
                Fragment(
                    FragmentKind.heading,
                    line.start,
                    heading_end,
                    tuple(item.title for item in path),
                    heading.source_number,
                )
            )
        elif numbered or bullet:
            if after_colon:
                introduction, block = block, None
            end_block()
            block = Fragment(
                FragmentKind.numbered if numbered else FragmentKind.bullet,
                line.start,
                line.end,
                tuple(item.title for item in path),
                numbered[1] if numbered else None,
                text[introduction.start : introduction.end] if introduction else None,
            )
            introduction = None
        elif block and not (
            block.kind == FragmentKind.paragraph
            and text[block.end - 1] in ".!?…"
            and line.text[0].isupper()
        ):
            block = Fragment(
                block.kind,
                block.start,
                line.end,
                block.section_path,
                block.source_number,
                block.introduction,
            )
        else:
            end_block()
            if introduction:
                emit(introduction)
                introduction = None
            block = Fragment(
                FragmentKind.paragraph, line.start, line.end, tuple(item.title for item in path)
            )

    if introduction:
        emit(introduction)
    end_block()
    return fragments
