"""計算模組的測試。執行方式：python -m unittest discover tests"""

import unittest

from src.calculator import calculate_entry, estimate_1rm, format_kg, next_weight, ready_to_add_weight, summarize


def make_entry(weight, unit, load_type, reps, sets, bar=None, **extra):
    return {
        "date": "2026-12-12",
        "exercise": "測試動作",
        "weight": weight,
        "unit": unit,
        "load_type": load_type,
        "bar_weight_kg": bar,
        "reps": reps,
        "sets": sets,
        **extra,
    }


class SpecExamplesTest(unittest.TestCase):
    """AGENTS.md 第 5.5 節的 10 個驗證範例。"""

    CASES = [
        # 重量, 單位, 計算方式, 次數, 組數, 槓重, 1RM, Volume
        (60, "kg", "total", 8, 4, None, "76.0", "1920.0"),
        (80, "kg", "total", 5, 5, None, "93.3", "2000.0"),
        (100, "kg", "total", 1, 1, None, "100.0", "100.0"),
        (40, "kg", "total", 12, 3, None, "56.0", "1440.0"),
        (40, "kg", "total", 15, 3, None, "—", "1800.0"),
        (135, "lb", "total", 5, 3, None, "71.4", "918.5"),
        (20, "kg", "per_hand", 10, 3, None, "26.7", "1200.0"),
        (20, "kg", "per_side", 5, 5, 20, "70.0", "1500.0"),
        (20, "kg", "per_side", 5, 5, None, "—", "—"),
        (None, None, "bodyweight", 10, 3, None, "—", "—"),
    ]

    def test_examples(self):
        for weight, unit, load_type, reps, sets, bar, e1rm, volume in self.CASES:
            with self.subTest(weight=weight, unit=unit, load_type=load_type, reps=reps, bar=bar):
                result = calculate_entry(make_entry(weight, unit, load_type, reps, sets, bar))
                self.assertEqual(format_kg(result["e1rm_kg"]), e1rm)
                self.assertEqual(format_kg(result["volume_kg"]), volume)


class MissingDataTest(unittest.TestCase):
    def test_unknown_bar_weight_is_reported(self):
        result = calculate_entry(make_entry(20, "kg", "per_side", 5, 5))
        self.assertEqual(result["missing"], ["bar_weight_kg"])

    def test_missing_sets_still_estimates_1rm(self):
        result = calculate_entry(make_entry(60, "kg", "total", 8, None))
        self.assertEqual(result["missing"], ["sets"])
        self.assertIsNone(result["volume_kg"])
        self.assertAlmostEqual(result["e1rm_kg"], 76.0)

    def test_missing_unit_or_load_type_is_not_guessed(self):
        for entry, name in [
            (make_entry(60, None, "total", 8, 4), "unit"),
            (make_entry(60, "kg", None, 8, 4), "load_type"),
        ]:
            with self.subTest(name=name):
                result = calculate_entry(entry)
                self.assertEqual(result["missing"], [name])
                self.assertIsNone(result["volume_kg"])
                self.assertIsNone(result["e1rm_kg"])

    def test_bodyweight_is_not_treated_as_missing(self):
        result = calculate_entry(make_entry(None, None, "bodyweight", 10, 3))
        self.assertEqual(result["missing"], [])
        self.assertNotEqual(result["note"], "")


class RuleTest(unittest.TestCase):
    def test_result_is_not_rounded(self):
        self.assertAlmostEqual(estimate_1rm(80, 5), 93.3333333, places=6)

    def test_dumbbell_1rm_is_marked_as_single_hand(self):
        result = calculate_entry(make_entry(20, "kg", "per_hand", 10, 3))
        self.assertEqual(result["e1rm_basis"], "單手")

    def test_invalid_values_raise_error(self):
        for entry in [
            make_entry(-5, "kg", "total", 8, 4),
            make_entry("60", "kg", "total", 8, 4),
            make_entry(60, "公斤", "total", 8, 4),
            make_entry(60, "kg", "unknown", 8, 4),
            make_entry(60, "kg", "total", 0, 4),
            make_entry(60, "kg", "total", 8.5, 4),
        ]:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                calculate_entry(entry)


class SummarizeTest(unittest.TestCase):
    def test_sets_with_different_weights_are_combined(self):
        groups = summarize([
            make_entry(60, "kg", "total", 8, 2),
            make_entry(70, "kg", "total", 5, 1),
        ])
        self.assertEqual(len(groups), 1)
        self.assertAlmostEqual(groups[0]["volume_kg"], 60 * 8 * 2 + 70 * 5)
        self.assertAlmostEqual(groups[0]["best_1rm"]["總重"], 70 * (1 + 5 / 30))
        self.assertTrue(groups[0]["complete"])

    def test_dates_are_kept_separate(self):
        groups = summarize([
            make_entry(60, "kg", "total", 8, 2),
            make_entry(60, "kg", "total", 8, 2, date="2026-12-14"),
        ])
        self.assertEqual([g["date"] for g in groups], ["2026-12-12", "2026-12-14"])

    def test_single_hand_and_total_1rm_are_not_mixed(self):
        groups = summarize([
            make_entry(20, "kg", "per_hand", 10, 3),
            make_entry(50, "kg", "total", 10, 3),
        ])
        self.assertEqual(set(groups[0]["best_1rm"]), {"單手", "總重"})

    def test_missing_data_marks_group_incomplete(self):
        groups = summarize([
            make_entry(60, "kg", "total", 8, 4),
            make_entry(20, "kg", "per_side", 5, 5),
        ])
        self.assertAlmostEqual(groups[0]["volume_kg"], 1920)
        self.assertFalse(groups[0]["complete"])


if __name__ == "__main__":
    unittest.main()


class NextWeightTest(unittest.TestCase):
    """doc_001：比目標次數多做 1～2 下時，重量增加 2～10%。"""

    def entry(self, **changes):
        return {"weight": 20, "unit": "kg", "load_type": "total", "bar_weight_kg": None, **changes}

    def test_ready_only_after_target(self):
        self.assertTrue(ready_to_add_weight(17, 16))
        self.assertTrue(ready_to_add_weight(20, 16))
        self.assertFalse(ready_to_add_weight(16, 16))
        self.assertFalse(ready_to_add_weight(17, None))
        self.assertFalse(ready_to_add_weight(None, 16))

    def test_weight_range(self):
        low, high = next_weight(self.entry())
        self.assertAlmostEqual(low, 20.4)
        self.assertAlmostEqual(high, 22.0)
        low, high = next_weight(self.entry(load_type="per_hand", weight=12))
        self.assertAlmostEqual(high, 13.2)
        # 單邊：含槓總重 60 kg 增加 2～10%，再換回單邊槓片（(61.2 - 20) ÷ 2、(66 - 20) ÷ 2）
        low, high = next_weight(self.entry(load_type="per_side", bar_weight_kg=20))
        self.assertAlmostEqual(low, 20.6)
        self.assertAlmostEqual(high, 23.0)
        self.assertAlmostEqual(next_weight(self.entry(unit="lb", weight=100))[1], 110.0)

    def test_missing_data_is_not_guessed(self):
        for changes in ({"weight": None}, {"unit": None}, {"load_type": None}, {"load_type": "bodyweight"},
                        {"load_type": "per_side"}):
            with self.subTest(changes=changes):
                self.assertIsNone(next_weight(self.entry(**changes)))
