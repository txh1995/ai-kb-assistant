"""本地文档内容提取：支持 docx / xlsx / pptx / pdf / 纯文本，无需额外依赖。"""

import io
import re
import zipfile
import zlib
from xml.etree import ElementTree

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
S_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
MAX_EXTRACT_CHARS = 60000


def _read_zip_xml(data: bytes, name: str) -> ElementTree.Element | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if name not in archive.namelist():
                return None
            return ElementTree.fromstring(archive.read(name))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
        return None


def _docx_text(data: bytes) -> str:
    root = _read_zip_xml(data, "word/document.xml")
    if root is None:
        raise ValueError("无法解析 docx 文档")
    paragraphs: list[str] = []
    for paragraph in root.iter(f"{W_NS}p"):
        parts: list[str] = []
        for node in paragraph.iter():
            if node.tag == f"{W_NS}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{W_NS}tab":
                parts.append("\t")
            elif node.tag == f"{W_NS}br":
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            paragraphs.append(line)
    return "\n".join(paragraphs)


def _pptx_text(data: bytes) -> str:
    slides: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted(
            (
                name
                for name in archive.namelist()
                if re.match(r"ppt/slides/slide\d+\.xml$", name)
            ),
            key=lambda item: int(re.findall(r"\d+", item)[0]),
        )
        for name in names:
            try:
                root = ElementTree.fromstring(archive.read(name))
            except ElementTree.ParseError:
                continue
            texts = [
                str(node.text).strip()
                for node in root.iter(f"{A_NS}t")
                if node.text and str(node.text).strip()
            ]
            if texts:
                slides.append("\n".join(texts))
    return "\n\n".join(slides)


def _xlsx_text(data: bytes) -> str:
    shared: list[str] = []
    shared_root = _read_zip_xml(data, "xl/sharedStrings.xml")
    if shared_root is not None:
        for item in shared_root.iter(f"{S_NS}si"):
            shared.append("".join(node.text or "" for node in item.iter(f"{S_NS}t")))
    rows_out: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted(
            name for name in archive.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", name)
        )
        for name in names:
            try:
                root = ElementTree.fromstring(archive.read(name))
            except ElementTree.ParseError:
                continue
            for row in root.iter(f"{S_NS}row"):
                cells: list[str] = []
                for cell in row.iter(f"{S_NS}c"):
                    cell_type = cell.get("t")
                    value_node = cell.find(f"{S_NS}v")
                    inline = cell.find(f"{S_NS}is")
                    if cell_type == "s" and value_node is not None and value_node.text:
                        try:
                            cells.append(shared[int(value_node.text)])
                        except (ValueError, IndexError):
                            cells.append(value_node.text)
                    elif cell_type == "inlineStr" and inline is not None:
                        cells.append("".join(node.text or "" for node in inline.iter(f"{S_NS}t")))
                    elif value_node is not None and value_node.text:
                        cells.append(value_node.text)
                line = "\t".join(item for item in cells if item != "")
                if line:
                    rows_out.append(line)
    return "\n".join(rows_out)


def _unescape_pdf_text(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        if token.startswith("\\"):
            mapping = {"n": "\n", "r": "\r", "t": "\t", "(": "(", ")": ")", "\\": "\\"}
            return mapping.get(token[1:], token[1:])
        try:
            if token.startswith("<"):
                raw = bytes.fromhex(token[1:-1])
                return raw.decode("utf-16-be", errors="ignore")
            return chr(int(token[1:], 8))
        except ValueError:
            return ""

    return re.sub(r"(\\[nrt()\\]|\\[0-7]{1,3}|<[0-9A-Fa-f]+>)", replace, value)


def _pdf_text(data: bytes) -> str:
    chunks: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, flags=re.DOTALL):
        raw = match.group(1)
        try:
            content = zlib.decompress(raw)
        except zlib.error:
            content = raw
        text = content.decode("latin-1", errors="ignore")
        for block in re.findall(r"\((?:\\.|[^\\()])*\)\s*Tj|\[(.*?)\]\s*TJ", text, flags=re.DOTALL):
            pieces = re.findall(r"\((?:\\.|[^\\()])*\)", block or "")
            joined = "".join(
                _unescape_pdf_text(piece[1:-1]) for piece in pieces
            )
            if joined.strip():
                chunks.append(joined.strip())
        lines = re.findall(r"\((?:\\.|[^\\()])*\)\s*Tj", text)
        for line in lines:
            value = _unescape_pdf_text(line[1 : line.rfind(")")])
            if value.strip():
                chunks.append(value.strip())
    # 去重并保持出现顺序
    seen: set[str] = set()
    result: list[str] = []
    for chunk in chunks:
        if chunk not in seen:
            seen.add(chunk)
            result.append(chunk)
    return "\n".join(result)


def extract_document_text(filename: str, data: bytes) -> str:
    """按文件类型提取纯文本；无法识别类型时尝试按 UTF-8 文本读取。"""
    lowered = filename.lower()
    if lowered.endswith(".docx"):
        text = _docx_text(data)
    elif lowered.endswith(".pptx"):
        text = _pptx_text(data)
    elif lowered.endswith((".xlsx", ".xlsm")):
        text = _xlsx_text(data)
    elif lowered.endswith(".pdf"):
        text = _pdf_text(data)
    elif lowered.endswith((".doc", ".xls", ".ppt")):
        raise ValueError("暂不支持旧版 Office 格式，请另存为 .docx / .xlsx / .pptx 后重试")
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("gb18030", errors="ignore")
    return text.strip()[:MAX_EXTRACT_CHARS]
