"""報告範圍、HTML 內容與匯出流程的測試。不會呼叫 Groq，也不會讀取個人紀錄。"""

import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import app
from src.analysis import period_summary, select_days, week_comparison
from src.llm import LLMError
from src.report import DISCLAIMER, SINGLE, WEEK, build_report, render_text, report_entries
from src.storage import SAMPLE_LOG, load_log

HISTORY = load_log(SAMPLE_LOG)
END = "2026-12-07"
PROFILE = {"goal": "增肌", "experience": "新手", "days_per_week": 3, "equipment": ["槓鈴"], "injuries": "無"}
DOC = {"doc_id": "doc_001", "title": "漸進超負荷", "source_title": "來源一", "source_url": "https://example.com/1",
       "source2_title": "來源二", "source2_url": "https://example.com/2", "accessed": "2026-12-13"}
RESULT = {"blocked": "", "notice": "", "text": "## 訓練建議\n1. **維持重量** [doc_001]", "problems": {}, "goal_note": "",
          "comparison": ["臥推：比較結果"], "references": [DOC], "used": ["gpt-oss-120b"]}


def report(scope=SINGLE, **options):
    return build_report(HISTORY, END, scope, options.pop("profile", PROFILE), **{"result": RESULT, **options})


class PeriodTest(unittest.TestCase):
    def test_week_is_seven_days(self):
        dates = {entry["date"] for entry in report_entries(HISTORY, END, WEEK)}
        self.assertEqual(dates, {"2026-12-03", "2026-12-07"})  # 11-30 剛好在 7 天之外
        self.assertEqual({entry["date"] for entry in report_entries(HISTORY, END, SINGLE)}, {END})

    def test_summary(self):
        summary = period_summary(select_days(HISTORY, END))
        self.assertEqual((summary["days"], summary["exercises"], summary["sets"]), (1, 3, 11))
        self.assertAlmostEqual(summary["volume_kg"], 60 * 7 * 4 + 77.5 * 7 * 4 + 12 * 2 * 11 * 3)
        self.assertTrue(summary["complete"])
        self.assertFalse(period_summary([{**HISTORY[0], "sets": None}])["complete"])
        self.assertIsNone(period_summary([])["volume_kg"])

    def test_week_comparison(self):
        lines = week_comparison(HISTORY, END)
        self.assertIn("訓練了 2 天", lines[0])
        self.assertIn("2026-11-30", lines[1])
        self.assertIn("增加", lines[2])
        self.assertIn("沒有紀錄", week_comparison(HISTORY, "2026-10-19")[1])


class ReportTest(unittest.TestCase):
    def test_contains_every_part(self):
        html = report(today=date(2026, 12, 13))
        for text in ("重點摘要", "個人設定", "訓練紀錄", "計算結果", "趨勢圖", "訓練建議", "參考來源", "可能停滯", "專案自訂",
                     "https://example.com/1", "https://example.com/2", "gpt-oss-120b", DISCLAIMER, "2026-12-13"):
            with self.subTest(text=text):
                self.assertIn(text, html)
        self.assertEqual(html.count("data:image/png;base64,"), 3)
        self.assertNotIn("示範報告", html)
        self.assertIn("示範報告", report(sample=True))

    def test_future_records_are_not_used(self):
        html = build_report(HISTORY, "2026-10-19", SINGLE, PROFILE, RESULT)
        self.assertNotIn("2026-12-07", html)
        self.assertNotIn("data:image", html)
        self.assertIn("無法畫出趨勢", html)

    def test_user_text_cannot_become_code(self):
        bad = '<script>alert(1)</script><img src=x onerror="x">'
        history = [{**HISTORY[0], "exercise": bad, "note": bad}]
        result = {**RESULT, "text": f"## {bad}\n- **{bad}**", "comparison": [bad], "notice": bad,
                  "references": [{**DOC, "title": bad}]}
        html = build_report(history, history[0]["date"], SINGLE, {**PROFILE, "injuries": bad}, result)
        self.assertNotIn("<script", html)
        self.assertNotIn("<img src=x", html)

    def test_report_without_advice(self):
        html = report(result=None, error="已達到使用額度", scope=WEEK)
        self.assertIn("已達到使用額度", html)
        self.assertIn("這 7 天", html)
        self.assertIn("data:image", html)

    def test_blocked_and_failed_safety(self):
        html = report(result={"blocked": "## 立即就醫\n撥打 **119**"})
        self.assertIn("<strong>119</strong>", html)
        self.assertNotIn("<h2>建議</h2>", html)
        html = report(result={**RESULT, "text": "", "references": [], "problems": {"安全": ["x"]}})
        self.assertIn("沒有通過<strong>安全檢查</strong>", html)

    def test_render_text(self):
        html = render_text("## 標題\n1. **重點**：內容\n- 甲\n- 乙\n結尾")
        self.assertEqual(html, "<h2>標題</h2>\n<p>1. <strong>重點</strong>：內容</p>\n<ul><li>甲</li><li>乙</li></ul>\n<p>結尾</p>")


class ExportTest(unittest.TestCase):
    def export(self, scope=SINGLE, end=END, goal="增肌", text="", **advise):
        with patch("app.advise", **advise) as mock:
            status, files = app.on_report(text, goal, "新手", 3, ["槓鈴"], "無", False, scope, end)
        self.assertEqual([Path(file).suffix for file in files], [".html", ".docx"])
        return status, files[0], mock

    def test_export(self):
        status, file, mock = self.export(WEEK, return_value=RESULT)
        self.assertIn("✅", status)
        self.assertEqual(Path(file).name, "健身報告_2026-12-07_一週.html")
        self.assertIn("示範報告", Path(file).read_text(encoding="utf-8"))
        self.assertEqual(len(mock.call_args.args[1]), 5)
        self.assertIn("這 7 天", mock.call_args.kwargs["summary_lines"][0])

    def test_unresolved_problems_are_not_reported_as_success(self):
        status, file, _ = self.export(return_value={**RESULT, "problems": {"數字": ["99 公斤"]}})
        self.assertIn("沒有通過檢查", status)
        self.assertIn("99 公斤", Path(file).read_text(encoding="utf-8"))

    def test_model_failure_still_exports(self):
        status, file, _ = self.export(side_effect=LLMError("已達到使用額度"))
        self.assertIn("沒有訓練建議", status)
        self.assertIn("已達到使用額度", Path(file).read_text(encoding="utf-8"))

    def test_missing_input_does_not_export(self):
        for options in ({"goal": None}, {"end": None}, {"end": "2020-01-01"}, {"scope": "全部"}):
            with self.subTest(options=options), patch("src.advisor.call_llm", side_effect=AssertionError):
                values = {"scope": SINGLE, "end": END, "goal": "增肌", **options}
                status, file = app.on_report("", values["goal"], "新手", 3, ["槓鈴"], "無", False, values["scope"], values["end"])
                self.assertIn("⚠️", status)
                self.assertIsNone(file)

    def test_severe_symptom_is_in_report(self):
        with patch("src.advisor.call_llm", side_effect=AssertionError):
            status, files = app.on_report("", None, None, None, [], "胸痛", False, SINGLE, END)
        self.assertIn("沒有包含訓練建議", status)
        self.assertIn("119", Path(files[0]).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
