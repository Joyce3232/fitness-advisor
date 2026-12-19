"""解析模組的測試。以假的模型回覆測試程式邏輯，不會呼叫 Groq。"""

import json
import unittest
from datetime import date

from src.llm import LLMFormatError
from src.parser import (
    FIELDS, ParseError, check_format, check_values, normalize_exercise, parse_text, resolve_date,
    split_direction, unit_is_guessed,
)

TODAY = date(2026, 12, 13)


def make_raw(**changes):
    entry = {
        "date": None, "exercise": "臥推", "weight": 60, "unit": "kg", "load_type": "total",
        "bar_weight_kg": None, "reps": 8, "sets": 4, "rpe": None, "note": "",
    }
    return {**entry, **changes}


def reply(*entries):
    return json.dumps({"entries": list(entries)}, ensure_ascii=False)


class FakeModel:
    """依序回傳準備好的內容，並記錄每次收到的訊息。"""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.messages = []

    def __call__(self, system, user, json_mode=False):
        self.messages.append(user)
        result = self.replies.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class ParseTextTest(unittest.TestCase):
    def test_normal(self):
        entries, issues = parse_text("臥推 4 組", today=TODAY, call=FakeModel(reply(make_raw())))
        self.assertEqual(entries, [make_raw()])
        self.assertEqual(issues, [])

    def test_empty_input_does_not_call_model(self):
        model = FakeModel()
        with self.assertRaises(ParseError):
            parse_text("  ", call=model)
        self.assertEqual(model.messages, [])

    def test_retry_includes_error(self):
        model = FakeModel("不是 JSON", reply(make_raw(reps="8")), reply(make_raw()))
        entries, _ = parse_text("臥推 4 組", today=TODAY, call=model)
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(model.messages), 3)
        self.assertIn("不是正確的 JSON", model.messages[1])
        self.assertIn("reps", model.messages[2])

    def test_stop_after_two_retries(self):
        model = FakeModel("x", LLMFormatError("x"), "x", reply(make_raw()))
        with self.assertRaises(ParseError):
            parse_text("臥推", call=model)
        self.assertEqual(len(model.messages), 3)

    def test_merge_adjacent_same_sets(self):
        rows = [make_raw(sets=1), make_raw(sets=1), make_raw(sets=1, reps=6)]
        entries, _ = parse_text("臥推", today=TODAY, call=FakeModel(reply(*rows)))
        self.assertEqual([(e["reps"], e["sets"]) for e in entries], [(8, 2), (6, 1)])

    def test_lost_sets_are_retried(self):
        text = "臥推 60 公斤 8 下、8 下、6 下"
        rows = [make_raw(sets=1), make_raw(sets=1), make_raw(sets=1, reps=6)]
        model = FakeModel(reply(rows[0]), reply(*rows))
        entries, issues = parse_text(text, today=TODAY, call=model)
        self.assertIn("8、6", model.messages[1])
        self.assertEqual(sum(entry["sets"] for entry in entries), 3)
        self.assertEqual(issues, [])

    def test_lost_sets_are_reported_after_retries(self):
        model = FakeModel(*[reply(make_raw(sets=1))] * 3)
        _, issues = parse_text("臥推 60 公斤 8 下、８ 下", today=TODAY, call=model)
        self.assertEqual(len(model.messages), 3)
        self.assertEqual([issue["index"] for issue in issues], [None])

    def test_rest_time_is_not_a_lost_number(self):
        rows = [make_raw(sets=1), make_raw(sets=1)]
        for rest in ("休息10秒", "休息 1.5 分鐘", "休息1分30秒", "組間休 60-90 秒", "rest 90s"):
            with self.subTest(rest):
                model = FakeModel(reply(*rows))
                _, issues = parse_text(f"臥推\n60kg*8\n{rest}\n60kg*8", today=TODAY, call=model)
                self.assertEqual(issues, [])
        # 不是休息的秒數仍然要檢查。
        _, issues = parse_text("臥推 60kg*8 停留 5 秒", today=TODAY, call=FakeModel(*[reply(make_raw(sets=1))] * 3))
        self.assertIn("5", issues[0]["message"])

    def test_guessed_sets_are_retried(self):
        text = "12/2\n臥推\n60kg*8"
        model = FakeModel(reply(make_raw(date="12/2", sets=2)), reply(make_raw(date="12/2", sets=1)))
        entries, issues = parse_text(text, today=TODAY, call=model)
        self.assertIn("原文沒有寫 2 組", model.messages[1])
        self.assertEqual((entries[0]["sets"], issues), (1, []))

    def test_guessed_sets_are_reported_after_retries(self):
        rows = [make_raw(sets=1), make_raw(sets=2), make_raw(sets=1, reps=6)]
        _, issues = parse_text("臥推 60kg*8、60kg*8、60kg*6", today=TODAY, call=FakeModel(*[reply(*rows)] * 3))
        self.assertEqual([(issue["index"], issue["field"]) for issue in issues], [(0, "sets")])

    def test_direction_becomes_part_of_exercise(self):
        for note, expected in (("內側", ("臀部訓練機（內側）", "")), ("外側，有點累", ("臀部訓練機（外側）", "有點累")),
                               ("膝蓋內側痛", ("臀部訓練機", "膝蓋內側痛")), ("左側", ("臀部訓練機", "左側")), ("", ("臀部訓練機", ""))):
            with self.subTest(note):
                self.assertEqual(split_direction("臀部訓練機", note), expected)
        self.assertEqual(split_direction("臀部訓練機（內側）", "內側"), ("臀部訓練機（內側）", ""))

        rows = [make_raw(exercise="臀部訓練機", sets=1, note=note) for note in ("內側", "內側", "外側")]
        entries, _ = parse_text("臀部訓練機", today=TODAY, call=FakeModel(reply(*rows)))
        self.assertEqual([(e["exercise"], e["sets"]) for e in entries], [("臀部訓練機（內側）", 2), ("臀部訓練機（外側）", 1)])

    def test_guessed_unit_is_removed(self):
        log = "臥推\n20kg*15\n腿後勾\n15*12\n13.5x12"
        for text, weight, guessed in ((log, 20, False), (log, 15, True), (log, 13.5, True), ("臥推 60 4組8下", 60, True),
                                      ("深蹲 60、70、80 公斤各 5 下", 60, False), ("重量(kg)\n臥推 60*8", 60, False),
                                      ("臥推 4x60kg", 60, False), ("squat 225 LBS", 225, False), ("肩推四十公斤", 40, False)):
            with self.subTest(f"{text} {weight}"):
                self.assertEqual(unit_is_guessed(text, weight), guessed)
        entries, issues = parse_text("臥推 60 4組8下", today=TODAY, call=FakeModel(reply(make_raw())))
        self.assertIsNone(entries[0]["unit"])
        self.assertEqual([issue["field"] for issue in issues], ["unit"])

    def test_chinese_sets_are_accepted(self):
        for word, sets in (("兩", 2), ("二", 2), ("四", 4), ("十", 10), ("十二", 12)):
            with self.subTest(word):
                _, issues = parse_text(f"臥推{word}組", today=TODAY, call=FakeModel(reply(make_raw(sets=sets))))
                self.assertEqual(issues, [])

    def test_bodyweight_exercise_without_load_type(self):
        raw = make_raw(exercise="引體向上", weight=None, unit=None, load_type=None)
        entries, issues = parse_text("引體向上 4 組", today=TODAY, call=FakeModel(reply(raw)))
        self.assertEqual(entries[0]["load_type"], "bodyweight")
        self.assertEqual(issues, [])

    def test_unknown_date_is_reported(self):
        model = FakeModel(reply(make_raw(date="上週三")))
        entries, issues = parse_text("臥推 4 組", today=TODAY, call=model)
        self.assertIsNone(entries[0]["date"])
        self.assertEqual([issue["field"] for issue in issues], ["date"])


class CheckFormatTest(unittest.TestCase):
    def test_wrong_types(self):
        cases = [
            {"weight": "60"}, {"weight": True}, {"reps": 8.5}, {"sets": "4"}, {"unit": "公斤"},
            {"load_type": "barbell"}, {"exercise": ""}, {"note": None}, {"bar_weight_kg": 20},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                _, errors = check_format(reply(make_raw(**changes)))
                self.assertEqual(len(errors), 1)

    def test_missing_and_extra_fields(self):
        raw = make_raw(volume=1920)
        self.assertTrue(check_format(reply(raw))[1])
        del raw["volume"], raw["note"]
        self.assertTrue(check_format(reply(raw))[1])

    def test_wrong_structure(self):
        for text in ("[]", "{}", '{"entries": 1}', '{"entries": ["臥推"]}'):
            with self.subTest(text=text):
                self.assertTrue(check_format(text)[1])


class CheckValuesTest(unittest.TestCase):
    def fields(self, **changes):
        return [issue["field"] for issue in check_values(make_raw(**changes))]

    def test_missing(self):
        self.assertEqual(self.fields(unit=None, sets=None), ["unit", "sets"])
        self.assertEqual(self.fields(load_type="per_side"), ["bar_weight_kg"])

    def test_bodyweight_needs_no_weight(self):
        self.assertEqual(self.fields(load_type="bodyweight", weight=None, unit=None), [])

    def test_range_limits(self):
        self.assertEqual(self.fields(weight=500, reps=100, sets=20, rpe=10), [])
        self.assertEqual(self.fields(weight=501, reps=101, sets=21, rpe=11),
                         ["weight", "reps", "sets", "rpe"])
        self.assertEqual(self.fields(weight=-1, reps=0, sets=0), ["weight", "reps", "sets"])
        # 1102 磅約 499.9 公斤，1103 磅約 500.3 公斤
        self.assertEqual(self.fields(weight=1102, unit="lb"), [])
        self.assertEqual(self.fields(weight=1103, unit="lb"), ["weight"])


class NormalizeTest(unittest.TestCase):
    def test_exercise(self):
        self.assertEqual(normalize_exercise("Bench  Press"), "臥推")
        self.assertEqual(normalize_exercise("啞鈴臥推"), "啞鈴臥推")
        self.assertEqual(normalize_exercise("自創動作"), "自創動作")
        self.assertEqual(normalize_exercise("深蹲單邊"), "深蹲")
        self.assertEqual(normalize_exercise("單手啞鈴划船"), "啞鈴划船")

    def test_date(self):
        cases = {
            None: None, "今天": "2026-12-13", "昨天": "2026-12-12", "前天": "2026-12-11",
            "12/10": "2026-12-10", "12月10日": "2026-12-10", "2026-01-05": "2026-01-05",
            "12/25": "2025-12-25", "2/30": None, "上週三": None,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(resolve_date(text, TODAY), expected)

    def test_fields_match_spec(self):
        self.assertEqual(set(FIELDS), set(make_raw()))


if __name__ == "__main__":
    unittest.main()
