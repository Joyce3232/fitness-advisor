"""Word 報告的測試：內容要與 HTML 報告一致。不會呼叫 Groq，也不會讀取個人紀錄。"""

import unittest
from datetime import date
from io import BytesIO

from docx import Document

from src.report import DISCLAIMER, SINGLE
from src.report_docx import build_docx
from tests.test_report import DOC, END, HISTORY, PROFILE, RESULT


def read(data):
    """取出 Word 檔中所有段落與表格的文字，以及圖片數量。"""
    document = Document(BytesIO(data))
    texts = [paragraph.text for paragraph in document.paragraphs]
    texts += [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    return "\n".join(texts), len(document.inline_shapes), document


class DocxReportTest(unittest.TestCase):
    def test_contains_every_part(self):
        text, pictures, _ = read(build_docx(HISTORY, END, SINGLE, PROFILE, RESULT, today=date(2026, 12, 13)))
        for part in ("重點摘要", "個人設定", "訓練紀錄", "計算結果", "趨勢圖", "訓練建議", "參考來源", "可能停滯", "專案自訂",
                     "維持重量", "https://example.com/1", "https://example.com/2", "gpt-oss-120b", DISCLAIMER,
                     "2026-12-13", "臥推", "60"):
            with self.subTest(part=part):
                self.assertIn(part, text)
        self.assertEqual(pictures, 3)
        self.assertNotIn("**", text)
        self.assertNotIn("示範報告", text)
        self.assertIn("示範報告", read(build_docx(HISTORY, END, SINGLE, PROFILE, RESULT, sample=True))[0])

    def test_headings_and_bold(self):
        _, _, document = read(build_docx(HISTORY, END, SINGLE, PROFILE, RESULT))
        headings = [p.text for p in document.paragraphs if p.style.name.startswith("Heading")]
        self.assertIn("訓練建議", headings)
        bold = [run.text for p in document.paragraphs for run in p.runs if run.bold]
        self.assertIn("維持重量", bold)

    def test_without_advice_and_blocked(self):
        text = read(build_docx(HISTORY, END, SINGLE, PROFILE, None, error="已達到使用額度"))[0]
        self.assertIn("已達到使用額度", text)
        self.assertIn(DISCLAIMER, text)
        blocked = {**RESULT, "blocked": "請撥打 119", "text": ""}
        text = read(build_docx(HISTORY, END, SINGLE, PROFILE, blocked))[0]
        self.assertIn("119", text)
        self.assertNotIn("參考來源", text)

    def test_user_text_stays_plain_text(self):
        bad = '<w:p>x</w:p><script>alert(1)</script>'
        history = [{**HISTORY[0], "exercise": bad, "note": bad}]
        result = {**RESULT, "text": f"## {bad}\n- **{bad}**", "references": [{**DOC, "title": bad}]}
        text = read(build_docx(history, history[0]["date"], SINGLE, {**PROFILE, "injuries": bad}, result))[0]
        self.assertIn(bad, text)  # 原樣顯示為文字，沒有變成 Word 的格式


if __name__ == "__main__":
    unittest.main()
