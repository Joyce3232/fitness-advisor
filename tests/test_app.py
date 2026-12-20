"""公開網址的登入設定測試，不會讀取真正的 .env，也不會連線。"""

import os
import unittest
from unittest.mock import patch

import app
from src.parser import check_values


class ShareTest(unittest.TestCase):
    def options(self, share, **env):
        with patch("app.load_dotenv"), patch.dict(os.environ, env, clear=True):
            return app.launch_options(share)

    def test_local_is_never_shared(self):
        self.assertIs(self.options(False, GRADIO_SHARE="True")["share"], False)

    def test_share_requires_username_and_password(self):
        for env in ({}, {"SHARE_USERNAME": "guest"}, {"SHARE_PASSWORD": "long-enough"},
                    {"SHARE_USERNAME": "guest", "SHARE_PASSWORD": "   "}):
            with self.subTest(env=list(env)), self.assertRaises(ValueError):
                self.options(True, **env)

    def test_short_password_is_rejected_without_showing_it(self):
        with self.assertRaises(ValueError) as context:
            self.options(True, SHARE_USERNAME="guest", SHARE_PASSWORD="abc1234")
        self.assertNotIn("abc1234", str(context.exception))

    def test_share_uses_login(self):
        options = self.options(True, SHARE_USERNAME="guest", SHARE_PASSWORD="long-enough")
        self.assertIs(options["share"], True)
        self.assertEqual(options["auth"], ("guest", "long-enough"))


class AdviseTest(unittest.TestCase):
    ROW = ["2026-12-13", "臥推", "60", "kg", "總重", "", "8", "4", "", ""]
    END = "2026-12-07"  # 示範紀錄中有資料的日期

    def test_missing_data_is_explained_without_calling_model(self):
        profile = ("增肌", "新手", 3, ["槓鈴"], "無", False)
        with patch("src.advisor.call_llm", side_effect=AssertionError):
            self.assertIn("請先儲存訓練紀錄", app.on_advise("", *profile, app.SINGLE, None))
            self.assertIn("這段期間沒有紀錄", app.on_advise("", *profile, app.SINGLE, "2020-01-01"))
            message = app.on_advise("", "增肌", None, None, [], " ", False, app.SINGLE, self.END)
        for label in ("訓練經驗", "天數", "器材", "傷病"):
            self.assertIn(label, message)
        self.assertNotIn("訓練目標", message)

    def test_advice_uses_saved_records_and_history(self):
        with patch("app.advise", return_value={"blocked": "停止", "risk": {}}) as mock:
            message = app.on_advise("", "增肌", "新手", 3, ["槓鈴"], "無", False, app.WEEK, self.END)
        entries, history = mock.call_args.args[1], mock.call_args.kwargs["history"]
        self.assertTrue(entries and all(entry["date"] <= self.END for entry in entries))
        self.assertGreater(len(history), len(entries))
        self.assertIn("這 7 天", mock.call_args.kwargs["summary_lines"][0])
        self.assertIn("虛構的示範資料", message)

    def test_target_reps_is_optional_and_checked(self):
        self.assertEqual([app.parse_target(value) for value in ("", None, " 16 ", "0", "1.5", "abc", "101")],
                         [None, None, 16, False, False, False, False])
        profile = ("增肌", "新手", 3, ["槓鈴"], "無", False, app.SINGLE, self.END)
        with patch("app.advise", side_effect=AssertionError):
            self.assertEqual(app.on_advise("", *profile, target_reps="十六"), app.TARGET_ERROR)
            self.assertEqual(app.on_report("", *profile, target_reps="0"), (app.TARGET_ERROR, None))
        with patch("app.advise", return_value={"blocked": "停止", "risk": {}}) as mock:
            app.on_advise("", *profile, target_reps="16")
        self.assertEqual(mock.call_args.args[0]["target_reps"], 16)

    def test_severe_symptom_is_warned_everywhere(self):
        row = [*self.ROW[:-1], "胸痛"]
        with patch("src.advisor.call_llm", side_effect=AssertionError):
            self.assertIn("119", app.on_advise("胸痛", None, None, None, [], "", False, app.SINGLE, self.END))
        self.assertIn("119", app.on_calculate([row])[0])
        with patch("app.parse_text", side_effect=app.ParseError("失敗")):
            self.assertIn("119", app.on_parse("臥推時胸痛")[1])

    def test_missing_unit_becomes_kg_with_reminder(self):
        def parse(text, *rows):
            entries = [{"date": "2026-12-14", "exercise": "腿推", "weight": weight, "unit": unit, "load_type": "total" if weight else None,
                        "bar_weight_kg": None, "reps": 10, "sets": 1, "rpe": None, "note": ""} for weight, unit in rows]
            issues = [issue for index, entry in enumerate(entries) for issue in check_values(entry, index)]
            with patch("app.parse_text", return_value=(entries, issues)):
                table, status, *_ = app.on_parse(text)
            return [row[3] for row in table], status

        units, status = parse("腿推 20kg*10、13.5*10、14*10", (20, "kg"), (13.5, None), (14, None))
        self.assertEqual(units, ["kg", "kg", "kg"])
        self.assertIn("第 2、3 列：沒有寫單位，先填入 kg", status)
        self.assertNotIn("缺少單位", status)

        # 出現磅時可能混用單位，所以留空。
        units, status = parse("腿推 100 lb、50", (100, "lb"), (50, None))
        self.assertNotIn("kg", units)
        self.assertIn("第 2 列：缺少單位", status)

        # 沒有重量時不填單位。
        self.assertNotIn("kg", parse("腿推", (None, None))[0])

    def test_failed_safety_check_is_explained(self):
        result = {"blocked": "", "notice": "提醒", "text": "", "problems": {"安全": ["x"]}, "used": ["m"],
                  "comparison": ["臥推：沒有更早的紀錄"]}
        self.assertIn("不顯示", app.format_advice(result))
        self.assertIn("## 與過去比較", app.format_advice(result))


class AskTest(unittest.TestCase):
    REPLY = {"text": "回答 [doc_005]", "references": [], "problems": {}, "used": []}

    def test_question_is_shown_first(self):
        self.assertEqual(app.add_question("  ", []), ([], "", ""))
        messages, box, pending = app.add_question(" RPE 是什麼？ ", [])
        self.assertEqual((messages, box, pending), ([{"role": "user", "content": "RPE 是什麼？"}], "", "RPE 是什麼？"))
        self.assertEqual(app.add_question("8~12 下還是 6~8 下？", [])[2], "8～12 下還是 6～8 下？")

    def test_empty_question_does_nothing(self):
        with patch("app.answer") as mock:
            self.assertEqual(app.on_ask("", [], ""), [])
        mock.assert_not_called()

    def test_only_real_advice_is_passed(self):
        real = "## 本次表現\n…\n## 訓練建議\n1. …"
        for advice, expected in ((app.ADVICE_HINT, ""), (real, real)):
            with patch("app.answer", return_value=self.REPLY) as mock:
                messages = app.on_ask("為什麼？", [{"role": "user", "content": "為什麼？"}], advice)
            self.assertEqual(mock.call_args.args, ("為什麼？", expected))
            self.assertEqual([message["role"] for message in messages], ["user", "assistant"])

    def test_errors_are_shown_in_chat(self):
        with patch("app.answer", side_effect=app.LLMError("額度不足")):
            messages = app.on_ask("RPE 是什麼？", [], "")
        self.assertEqual(messages[-1]["content"], "⚠️ 額度不足")

if __name__ == "__main__":
    unittest.main()
