"""讀取使用者上傳的訓練紀錄檔（.docx 或 .txt），轉成文字。

只取出文字，不解析也不計算。內容會先放進輸入框，由使用者確認後才送出解析。
.docx 是壓縮檔，文字在 word/document.xml，所以用 Python 內建的功能就能讀取。
"""

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

FILE_TYPES = [".docx", ".txt"]
MAX_CHARS = 1000
MAX_FILE_MB = 2
MAX_XML_BYTES = 10 * 1024 * 1024  # 避免解壓縮後大到讓程式停住

_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ImportFileError(Exception):
    """無法讀取檔案。訊息可以直接顯示給使用者。"""


def read_record(path):
    """讀取檔案並回傳整理過的文字。檔案太大、內容太長或沒有文字時丟出 ImportFileError。"""
    path = Path(path)
    kind = path.suffix.lower()
    if kind not in FILE_TYPES:
        raise ImportFileError("只能上傳 .docx 或 .txt。舊版的 .doc 請先在 Word 另存成 .docx。")
    if path.stat().st_size > MAX_FILE_MB * 1024 * 1024:
        raise ImportFileError(f"檔案超過 {MAX_FILE_MB} MB，請只保留訓練紀錄的文字再上傳。")
    text = _clean(_read_docx(path) if kind == ".docx" else _read_txt(path.read_bytes()))
    if not text:
        raise ImportFileError("檔案中沒有找到文字。圖片裡的文字無法讀取，請改用打字輸入。")
    if len(text) > MAX_CHARS:
        raise ImportFileError(
            f"檔案有 {len(text)} 個字，超過一次可以解析的 {MAX_CHARS} 個字。請分成幾個檔案，或複製其中幾天的紀錄貼到輸入框。")
    return text


def _read_txt(data):
    """依序嘗試常見的編碼。舊版 Windows 記事本的中文可能是 Big5（cp950）。"""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "cp950"]
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise ImportFileError("無法辨識檔案的文字編碼，請用記事本另存成 UTF-8 再上傳。")


def _read_docx(path):
    try:
        with zipfile.ZipFile(path) as file:
            if file.getinfo("word/document.xml").file_size > MAX_XML_BYTES:
                raise ImportFileError("檔案內容太多，請只保留訓練紀錄的文字再上傳。")
            data = file.read("word/document.xml")
        if b"<!DOCTYPE" in data:  # 正常的 Word 檔不會有，避免惡意的 XML
            raise ValueError
        body = ElementTree.fromstring(data).find(f"{_WORD}body")
        return "\n".join(_blocks(body))
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, RuntimeError, NotImplementedError, ElementTree.ParseError) as error:
        raise ImportFileError("無法讀取這個 Word 檔，可能已損壞或設定了密碼。請另存成 .docx 或 .txt 再試一次。") from error


def _blocks(parent):
    """依照文件中的順序，取出段落與表格。表格的每一列合併成一行。"""
    for child in parent:
        if child.tag == f"{_WORD}p":
            yield _paragraph(child)
        elif child.tag == f"{_WORD}tbl":
            for row in child.iter(f"{_WORD}tr"):
                cells = [" ".join(_paragraph(p) for p in cell.iter(f"{_WORD}p")).strip() for cell in row.iter(f"{_WORD}tc")]
                yield " | ".join(cells) if any(cells) else ""
        elif child.tag in (f"{_WORD}sdt", f"{_WORD}sdtContent"):  # 內容控制項，例如範本的欄位
            yield from _blocks(child)


def _paragraph(paragraph):
    """合併段落中的文字。已刪除的追蹤修訂存在 delText，不會被讀取。"""
    symbols = {f"{_WORD}tab": " ", f"{_WORD}br": "\n", f"{_WORD}cr": "\n"}
    return "".join((node.text or "") if node.tag == f"{_WORD}t" else symbols.get(node.tag, "") for node in paragraph.iter())


def _clean(text):
    """統一換行，並移除多餘的空白與空行。"""
    lines = [re.sub(r"[ \t　\xa0]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)
