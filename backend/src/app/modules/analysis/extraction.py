import logging
import re
from collections.abc import Iterable, Iterator
from io import BytesIO
from typing import NamedTuple
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pydantic import ValidationError as SchemaValidationError
from pypdf import PdfReader, apply_configuration

from app.core.errors import ValidationError
from app.modules.analysis.schemas import MAX_TEXT_LENGTH, AnalysisExtractedText, AnalysisFileFormat
from app.modules.analysis.splitter import FragmentLimitExceeded, split_text

MAX_FILE_SIZE = 200_000
_MAX_DOCX_XML_SIZE = 4_000_000
_MAX_DOCX_COLUMNS = 1024
_MAX_PDF_STREAM_SIZE = 8_000_000
_BINARY_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]")
_WORD_NS = {
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/wordprocessingml/main",
}
_CONTENT_TYPES_NS = "{http://schemas.openxmlformats.org/package/2006/content-types}"
_DOCX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)

# Parser diagnostics can quote the source document.
_pdf_logger = logging.getLogger("pypdf")
_pdf_logger.addHandler(logging.NullHandler())
_pdf_logger.propagate = False


def extract_text(data: bytes, format: AnalysisFileFormat) -> AnalysisExtractedText:
    if not data:
        raise ValidationError("The file is empty", "analysis_file_empty")
    try:
        if format == "docx":
            text = _extract_docx(data)
        elif format == "pdf":
            text = _extract_pdf(data)
        else:
            text = data.decode("utf-8-sig")
            if _BINARY_CONTROLS.search(text) or text.lstrip().startswith(("%PDF-", "{\\rtf")):
                raise ValueError("The file is not plain text")
    except ValidationError:
        raise
    except Exception:
        # Keep document contents and parser diagnostics out of the response.
        raise ValidationError(
            "The file is damaged or does not match the selected format", "analysis_file_invalid"
        ) from None

    if not text.strip():
        code = "analysis_file_pdf_no_text" if format == "pdf" else "analysis_file_empty"
        raise ValidationError("The file does not contain text", code)
    if len(text) > MAX_TEXT_LENGTH:
        raise _text_limit_error()
    try:
        result = AnalysisExtractedText(text=text)
    except SchemaValidationError:
        raise ValidationError("The file contains invalid text", "analysis_file_invalid") from None
    try:
        split_text(result.text)
    except FragmentLimitExceeded as exc:
        raise ValidationError(str(exc), "analysis_fragment_limit") from None
    return result


def _text_limit_error() -> ValidationError:
    return ValidationError(
        f"Extracted text exceeds the limit of {MAX_TEXT_LENGTH} characters", "analysis_text_limit"
    )


def _join_text(parts: Iterable[str], separator: str) -> str:
    output: list[str] = []
    size = 0
    for part in parts:
        if not part.strip():
            continue
        size += len(part) + (len(separator) if output else 0)
        if size > MAX_TEXT_LENGTH:
            raise _text_limit_error()
        output.append(part)
    return separator.join(output)


def _extract_pdf(data: bytes) -> str:
    if not data.startswith(b"%PDF-"):
        raise ValueError("Missing PDF header")
    with apply_configuration(
        maximum_declared_stream_length=_MAX_PDF_STREAM_SIZE,
        array_based_stream_maximum_output_length=_MAX_PDF_STREAM_SIZE,
        zlib_maximum_output_length=_MAX_PDF_STREAM_SIZE,
        brotli_maximum_output_length=_MAX_PDF_STREAM_SIZE,
        lzw_maximum_output_length=_MAX_PDF_STREAM_SIZE,
        run_length_maximum_output_length=_MAX_PDF_STREAM_SIZE,
        stream_decoding_work_maximum_length=2 * _MAX_PDF_STREAM_SIZE,
        stream_parsing_work_maximum_count=500_000,
        page_tree_maximum_entries=5000,
        xform_maximum_invocations_per_extraction=500,
        jbig2dec_binary=None,
    ):
        reader = _UnencryptedPdfReader(
            BytesIO(data), strict=True, xref_stream_maximum_entries=50_000
        )
        return _join_text((page.extract_text().strip() for page in reader.pages), "\n\n")


class _UnencryptedPdfReader(PdfReader):
    def _handle_encryption(self, password: str | bytes | None) -> None:
        # Reject before the reader tries to decrypt using the empty password.
        raise ValidationError("The PDF is encrypted", "analysis_file_pdf_encrypted")


class _DocumentTree(ET.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ValueError("DOCTYPE is not allowed in a Word document")


def _word_elements(element: ET.Element) -> ET.Element:
    # Normalize both WordprocessingML namespace variants for the same extraction paths.
    for node in element.iter():
        if not node.tag.startswith("{"):
            continue
        namespace, _, tag = node.tag[1:].partition("}")
        if namespace not in _WORD_NS:
            continue
        node.tag = tag
        prefix = f"{{{namespace}}}"
        for attribute, value in list(node.attrib.items()):
            if attribute.startswith(prefix):
                node.attrib[attribute.removeprefix(prefix)] = value
                del node.attrib[attribute]
    return element


def _extract_docx(data: bytes) -> str:
    remaining = _MAX_DOCX_XML_SIZE

    with ZipFile(BytesIO(data)) as archive:

        def read_xml(name: str, *, optional: bool = False) -> ET.Element:
            nonlocal remaining
            try:
                entry = archive.getinfo(name)
            except KeyError:
                if optional:
                    return ET.Element("")
                raise
            if entry.file_size > remaining:
                raise ValueError("Unpacked DOCX XML exceeds the limit")
            with archive.open(entry) as part:
                raw = part.read(remaining + 1)
            if len(raw) > remaining:
                raise ValueError("Unpacked DOCX XML exceeds the limit")
            remaining -= len(raw)
            return ET.fromstring(raw, parser=ET.XMLParser(target=_DocumentTree()))

        types = read_xml("[Content_Types].xml")
        if types.tag != f"{_CONTENT_TYPES_NS}Types" or not any(
            item.get("PartName") == "/word/document.xml"
            and item.get("ContentType") == _DOCX_CONTENT_TYPE
            for item in types.iterfind(f"{_CONTENT_TYPES_NS}Override")
        ):
            raise ValueError("Missing Word document content type")
        document = read_xml("word/document.xml")
        if document.tag.removeprefix("{").partition("}")[0] not in _WORD_NS:
            raise ValueError("Missing Word document namespace")
        body = _word_elements(document).find("body")
        if document.tag != "document" or body is None:
            raise ValueError("Missing Word document body")
        styles = _word_elements(read_xml("word/styles.xml", optional=True))
        numbering = _word_elements(read_xml("word/numbering.xml", optional=True))

    return _join_text(_WordDocument(styles, numbering).blocks(body), "\n\n")


def _integer(element: ET.Element, path: str, default: int = 0) -> int:
    node = element.find(path)
    return int(node.get("val", str(default))) if node is not None else default


def _blocks(element: ET.Element, tags: set[str]) -> Iterator[ET.Element]:
    for child in element:
        if child.tag in tags:
            yield child
        elif child.tag in {"sdt", "sdtContent", "customXml", "ins"}:
            yield from _blocks(child, tags)


class _Cell(NamedTuple):
    start: int
    end: int
    text: str


class _WordDocument:
    def __init__(self, styles: ET.Element, numbering: ET.Element) -> None:
        self.styles = {style.get("styleId"): style for style in styles.findall("style")}
        self.numbers = {item.get("numId"): item for item in numbering.findall("num")}
        self.levels = {
            (item.get("abstractNumId"), level.get("ilvl")): level
            for item in numbering.findall("abstractNum")
            for level in item.findall("lvl")
        }
        self.counters: dict[tuple[int, int], int] = {}

    def blocks(self, element: ET.Element) -> Iterator[str]:
        for block in _blocks(element, {"p", "tbl"}):
            yield self.paragraph(block) if block.tag == "p" else self.table(block)

    def paragraph(self, paragraph: ET.Element) -> str:
        replacements = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "\u2011"}
        text = "".join(
            node.text or "" if node.tag == "t" else replacements[node.tag]
            for child in paragraph
            if child.tag != "pPr"
            for node in child.iter()
            if node.tag == "t" or node.tag in replacements
        )
        if not text.strip():
            return ""
        style_id = paragraph.find("pPr/pStyle")
        style = self.styles.get(style_id.get("val")) if style_id is not None else None
        name = style.find("name") if style is not None else None
        style_name = name.get("val", "").casefold() if name is not None else ""
        outline = _integer(paragraph, "pPr/outlineLvl", -1)
        if outline == -1 and style is not None:
            outline = _integer(style, "pPr/outlineLvl", -1)
        if outline == -1 and (heading := re.fullmatch(r"heading\s*([1-9])", style_name)):
            outline = int(heading[1]) - 1
        if 0 <= outline <= 8:
            return f"{'#' * min(outline + 1, 6)} {text}"
        number = paragraph.find("pPr/numPr")
        if number is None and style is not None:
            number = style.find("pPr/numPr")
        if number is not None:
            prefix = self.list_prefix(number)
            return f"{prefix}{text}"
        if style_name.startswith("list bullet"):
            return f"- {text}"
        if style_name.startswith("list number"):
            key = (-1, 0)
            self.counters[key] = self.counters.get(key, 0) + 1
            return f"{self.counters[key]}) {text}"
        return text

    def list_prefix(self, number: ET.Element) -> str:
        number_id = _integer(number, "numId")
        if not number_id:
            return ""
        level = _integer(number, "ilvl")
        if not 0 <= level <= 8:
            raise ValueError("Invalid Word list level")
        concrete = self.numbers.get(str(number_id))
        if concrete is None:
            return "- "
        abstract = self.levels.get((str(_integer(concrete, "abstractNumId")), str(level)))
        override = concrete.find(f"lvlOverride[@ilvl='{level}']")
        replacement = override.find("lvl") if override is not None else None
        if replacement is not None:
            abstract = replacement
        if abstract is None:
            return "- "
        style = abstract.find("numFmt")
        if style is not None:
            if style.get("val") == "bullet":
                return f"{'  ' * level}- "
            if style.get("val") == "none":
                return ""
        start = _integer(abstract, "start", 1)
        if override is not None:
            start = _integer(override, "startOverride", start)
        for deeper in range(level + 1, 9):
            self.counters.pop((number_id, deeper), None)
        key = (number_id, level)
        self.counters[key] = self.counters.get(key, start - 1) + 1
        return f"{'  ' * level}{self.counters[key]}) "

    def table(self, table: ET.Element) -> str:
        return _join_text(self.table_rows(table), "\n")

    def table_rows(self, table: ET.Element) -> Iterator[str]:
        headers: list[_Cell] = []
        merged: dict[tuple[int, int], str] = {}
        look = table.find("tblPr/tblLook")
        formatted_header = look is not None and look.get("firstRow") in {"1", "true", "on"}
        in_header = True
        for index, row in enumerate(_blocks(table, {"tr"})):
            flag = row.find("trPr/tblHeader")
            is_header = in_header and (
                flag.get("val") not in {"0", "false", "off"}
                if flag is not None
                else index == 0 and formatted_header
            )
            in_header = is_header
            column = _integer(row, "trPr/gridBefore")
            next_merged: dict[tuple[int, int], str] = {}
            row_cells: list[_Cell] = []
            for cell in _blocks(row, {"tc"}):
                end = column + _integer(cell, "tcPr/gridSpan", 1)
                if not 0 <= column < end <= _MAX_DOCX_COLUMNS:
                    raise ValueError("Invalid Word table span")
                text = _join_text((" ".join(block.split()) for block in self.blocks(cell)), "; ")
                merge = cell.find("tcPr/vMerge")
                if merge is not None:
                    if merge.get("val") != "restart" and not text:
                        text = merged.get((column, end), "")
                    next_merged[column, end] = text
                if text:
                    row_cells.append(_Cell(column, end, text))
                column = end
            merged = next_merged
            if not row_cells:
                continue
            if is_header:
                headers.extend(row_cells)
                values = (cell.text for cell in row_cells)
            else:
                values = (self.label_cell(cell, headers) for cell in row_cells)
            yield "- " + _join_text(values, " | ")

    @staticmethod
    def label_cell(cell: _Cell, headers: list[_Cell]) -> str:
        labels = dict.fromkeys(
            header.text for header in headers if header.start < cell.end and header.end > cell.start
        )
        label = _join_text(labels, " / ")
        return f"{label}: {cell.text}" if label else cell.text
