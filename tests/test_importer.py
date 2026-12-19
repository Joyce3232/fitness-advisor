"""上傳檔案的讀取測試。測試檔都在暫存資料夾中產生，內容為虛構資料。"""

import tempfile
import unittest
import zipfile
from pathlib import Path

import app
from src.importer import MAX_CHARS, MAX_FILE_MB, ImportFileError, read_record

NAMESPACE = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def paragraph(text):
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


class ImporterTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def docx(self, body, before="", name="紀錄.docx"):
        path = self.folder / name
        with zipfile.ZipFile(path, "w") as file:
            file.writestr("word/document.xml", f"{before}<w:document {NAMESPACE}><w:body>{body}</w:body></w:document>")
        return path

    def assert_error(self, path, message):
        with self.assertRaises(ImportFileError) as context:
            read_record(path)
        self.assertIn(message, str(context.exception))

    def test_txt_encodings(self):
        text = "12/10\r\n\r\n臥推　60 公斤  4 組 8 下\r\n"
        for encoding in ("utf-8", "utf-8-sig", "utf-16", "cp950"):
            with self.subTest(encoding):
                self.assertEqual(read_record(self.write("a.TXT", text.encode(encoding))), "12/10\n臥推 60 公斤 4 組 8 下")

    def test_docx_keeps_order_of_paragraphs_and_tables(self):
        cells = "".join(f"<w:tc>{paragraph(text)}</w:tc>" for text in ("臥推", "60 kg", "4x8"))
        body = (paragraph("12/10") + f"<w:tbl><w:tr>{cells}</w:tr></w:tbl>"
                + "<w:p><w:r><w:t>深蹲</w:t><w:tab/><w:t>80 公斤</w:t><w:br/><w:t>有點累</w:t></w:r></w:p>")
        self.assertEqual(read_record(self.docx(body)), "12/10\n臥推 | 60 kg | 4x8\n深蹲 80 公斤\n有點累")

    def test_deleted_revision_is_ignored(self):
        body = "<w:p><w:del><w:r><w:delText>臥推 100</w:delText></w:r></w:del><w:ins><w:r><w:t>臥推 60</w:t></w:r></w:ins></w:p>"
        self.assertEqual(read_record(self.docx(body)), "臥推 60")

    def test_problems_are_explained(self):
        self.assert_error(self.write("a.doc", b"x"), ".docx")
        self.assert_error(self.write("a.docx", b"not a zip"), "無法讀取")
        self.assert_error(self.docx(paragraph("x"), before='<!DOCTYPE a [<!ENTITY b "c">]>'), "無法讀取")
        self.assert_error(self.docx(paragraph("  ")), "沒有找到文字")
        self.assert_error(self.write("a.txt", b""), "沒有找到文字")
        self.assert_error(self.write("a.txt", b"\xff\x00\x81\x00"), "編碼")
        self.assert_error(self.write("a.txt", b"a" * (MAX_FILE_MB * 1024 * 1024 + 1)), "MB")
        self.assert_error(self.write("a.txt", b"a" * (MAX_CHARS + 1)), str(MAX_CHARS))

    def test_upload_fills_textbox_and_removes_temporary_copy(self):
        path = self.write("a.txt", "臥推 60 公斤".encode())
        text, message = app.on_upload(str(path), "原本的文字")
        self.assertEqual(text, "臥推 60 公斤")
        self.assertIn("已被取代", message)
        self.assertFalse(path.exists())

    def test_failed_upload_keeps_text(self):
        text, message = app.on_upload(str(self.write("a.txt", b"")), "原本的文字")
        self.assertEqual(text, "原本的文字")
        self.assertIn("⚠️", message)


if __name__ == "__main__":
    unittest.main()
