"""確認表格與介面流程的測試。不會呼叫 Groq。"""

import unittest
from datetime import date
from unittest.mock import patch

import pandas as pd

import app
from src.llm import LLMError
from src.table import HEADERS, entries_to_rows, result_rows, rows_to_entries, summary_rows

TODAY = date(2026, 12, 13)


def make_row(**changes):
    row = {
        "date": "2026-12-13", "exercise": "臥推", "weight": "60", "unit": "kg", "load": "總重",
        "bar": "", "reps": "8", "sets": "4", "rpe": "", "note": "",
    }
    return list({**row, **changes}.values())


class TableTest(unittest.TestCase):
    def convert(self, **changes):
        return rows_to_entries([make_row(**changes)], TODAY)

    def test_round_trip(self):
        rows = [make_row(), make_row(load="單邊", bar="20", weight="22.5", rpe="8.5", note="累")]
        entries, errors, missing = rows_to_entries(rows, TODAY)
        self.assertEqual((errors, missing), ([], []))
        self.assertEqual(entries_to_rows(entries), rows)

    def test_changed_columns_are_rejected(self):
        for row in (make_row()[:-1], [*make_row(), "x"]):
            entries, errors, _ = rows_to_entries([row], TODAY)
            self.assertEqual(entries, [])
            self.assertIn("欄位被", errors[0])
        # 刪除一欄再新增一欄，數量相同但位置已經錯開。
        table = pd.DataFrame([make_row()], columns=HEADERS)
        self.assertEqual(rows_to_entries(table, TODAY)[0][0]["reps"], 8)
        moved = table.drop(columns="日期").assign(Header=None)
        self.assertIn("欄位被", rows_to_entries(moved, TODAY)[1][0])

    def test_accepts_common_input(self):
        entries, errors, _ = self.convert(date="12/10", exercise="bench press", unit="公斤", reps="8.0")
        self.assertEqual(errors, [])
        self.assertEqual(entries[0]["date"], "2026-12-10")
        self.assertEqual(entries[0]["exercise"], "臥推")
        self.assertEqual((entries[0]["unit"], entries[0]["reps"]), ("kg", 8))

    def test_errors(self):
        cases = [
            {"date": ""}, {"date": "上週三"}, {"exercise": ""}, {"weight": "六十"}, {"weight": "nan"},
            {"weight": "501"}, {"weight": "-1"}, {"unit": "g"}, {"load": "其他"}, {"bar": "20"},
            {"reps": "8.5"}, {"reps": "0"}, {"reps": "inf"}, {"sets": "21"}, {"rpe": "11"},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                _, errors, _ = self.convert(**changes)
                self.assertEqual(len(errors), 1, errors)
                self.assertTrue(errors[0].startswith("第 1 列："))

    def test_missing_data_still_allowed(self):
        entries, errors, missing = self.convert(load="單邊")
        self.assertEqual(errors, [])
        self.assertEqual(missing, ["第 1 列：缺少槓重"])
        self.assertEqual(result_rows(entries)[0][2:], ["—", "—", "—", "缺少槓重"])

    def test_skip_blank_rows(self):
        rows = [[""] * 10, [None] * 10, make_row(reps="")]
        entries, _, missing = rows_to_entries(rows, TODAY)
        self.assertEqual(len(entries), 1)
        self.assertEqual(missing, ["第 3 列：缺少次數"])

    def test_results(self):
        entries, _, _ = rows_to_entries([make_row(), make_row(load="單手", weight="20", reps="10", sets="3")], TODAY)
        self.assertEqual([row[2:5] for row in result_rows(entries)],
                         [["76.0", "總重", "1920.0"], ["26.7", "單手", "1200.0"]])
        self.assertEqual(summary_rows(entries)[0][2:], ["3120.0", "76.0（總重）、26.7（單手）", ""])

    def test_total_matches_proposal_example(self):
        """發想說明的範例：臥推與深蹲合計 3,920 公斤。"""
        rows = [make_row(), make_row(exercise="深蹲", weight="80", reps="5", sets="5")]
        entries, _, _ = rows_to_entries(rows, TODAY)
        self.assertEqual(summary_rows(entries)[-1], ["2026-12-13", "合計", "3920.0", "—", ""])

    def test_total_is_separate_by_date_and_notes_bodyweight(self):
        rows = [make_row(), make_row(exercise="引體向上", weight="", unit="", load="徒手"), make_row(date="2026-12-12")]
        entries, _, _ = rows_to_entries(rows, TODAY)
        totals = [row for row in summary_rows(entries) if row[1] == "合計"]
        self.assertEqual([(row[0], row[2]) for row in totals], [("2026-12-13", "1920.0"), ("2026-12-12", "1920.0")])
        self.assertIn("2 個動作中，有 1 個", totals[0][4])


class FlowTest(unittest.TestCase):
    ENTRY = {
        "date": None, "exercise": "臥推", "weight": 60, "unit": "kg", "load_type": "total",
        "bar_weight_kg": None, "reps": 8, "sets": 4, "rpe": None, "note": "",
    }

    def test_missing_date_uses_today(self):
        with patch("app.parse_text", return_value=([dict(self.ENTRY)], [])):
            rows, status, *_ = app.on_parse("臥推")
        self.assertEqual(rows[0][0], date.today().isoformat())
        self.assertIn("先填入今天", status)

    def test_unknown_date_stays_blank(self):
        issue = {"index": 0, "field": "date", "message": "無法判斷日期"}
        with patch("app.parse_text", return_value=([dict(self.ENTRY)], [issue])):
            rows, *_ = app.on_parse("臥推")
        self.assertEqual(rows[0][0], "")

    def test_failure_clears_old_data(self):
        with patch("app.parse_text", side_effect=LLMError("額度已滿")):
            rows, status, _, details, summary, advice = app.on_parse("臥推")
        self.assertEqual((rows, details, summary), ([], [], []))
        self.assertIn("額度已滿", status)

    def test_errors_block_calculation(self):
        status, details, summary, advice = app.on_calculate([make_row(), make_row(reps="abc")])
        self.assertIn("第 2 列", status)
        self.assertEqual((details, summary), ([], []))


if __name__ == "__main__":
    unittest.main()
