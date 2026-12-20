"""儲存、歷史分析與趨勢圖的測試。只使用暫存資料夾，不會讀寫 data/private/。"""

import gc
import tempfile
import threading
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

import app
from src.analysis import PLATEAU, PROGRESS, UNKNOWN, compare_with_history, overview, plateau_status
from src.calculator import change_percent
from src.report import trend_chart
from src.storage import SAMPLE_LOG, StorageError, add_entries, load_log, log_version, replace_log
from src.table import entries_to_rows


def make_entry(day, weight=60, reps=8, sets=3, **changes):
    entry = {"date": f"2026-11-{day:02}", "exercise": "臥推", "weight": weight, "unit": "kg", "load_type": "total",
             "bar_weight_kg": None, "reps": reps, "sets": sets, "rpe": None, "note": ""}
    return {**entry, **changes}


class TemporaryLog(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "private" / "training_log.csv"


class StorageTest(TemporaryLog):
    def test_round_trip_is_sorted(self):
        entries = [make_entry(9, note='有逗號, "引號"\n換行'), make_entry(2, 22.5, load_type="per_side", bar_weight_kg=20, rpe=8.5),
                   make_entry(3, None, unit=None, load_type="bodyweight", sets=None)]
        self.assertEqual(load_log(self.path), [])
        self.assertEqual(add_entries(self.path, entries), (3, 0))
        self.assertEqual(load_log(self.path), [entries[1], entries[2], entries[0]])

    def test_same_record_is_not_added_twice(self):
        add_entries(self.path, [make_entry(1)])
        self.assertEqual(add_entries(self.path, [make_entry(1), make_entry(2)]), (1, 1))
        self.assertEqual(len(load_log(self.path)), 2)

    def test_replace_keeps_backup(self):
        add_entries(self.path, [make_entry(1), make_entry(2)])
        replace_log(self.path, [make_entry(1, 70)], log_version(self.path))
        self.assertEqual(load_log(self.path)[0]["weight"], 70)
        backup = self.path.with_name("training_log.csv.bak")
        self.assertEqual(len(backup.read_text(encoding="utf-8-sig").splitlines()), 3)

    def test_replace_refuses_to_lose_data(self):
        add_entries(self.path, [make_entry(1)])
        old = log_version(self.path)
        with self.assertRaisesRegex(StorageError, "誤刪"):
            replace_log(self.path, [], old)
        add_entries(self.path, [make_entry(2)])
        with self.assertRaisesRegex(StorageError, "變動"):
            replace_log(self.path, [make_entry(1)], old)
        self.assertEqual(len(load_log(self.path)), 2)

    def test_damaged_file_is_reported_and_not_overwritten(self):
        add_entries(self.path, [make_entry(1)])
        good = self.path.read_text(encoding="utf-8-sig")
        for damaged in (good.replace("reps", "次數"), good.replace("total", "abc"), good.replace("60", "六十"),
                        good.replace("2026-11-01", "某天"), "", good + "2026-11-02,深蹲\n"):
            self.path.write_text(damaged, encoding="utf-8-sig")
            with self.subTest(damaged=damaged[-60:]), self.assertRaises(StorageError):
                add_entries(self.path, [make_entry(3)])
            self.assertEqual(self.path.read_text(encoding="utf-8-sig"), damaged)

    def test_locked_file_is_explained(self):
        add_entries(self.path, [make_entry(1)])
        with patch("src.storage.os.replace", side_effect=PermissionError), self.assertRaisesRegex(StorageError, "Excel"):
            add_entries(self.path, [make_entry(2)])
        self.assertEqual(len(load_log(self.path)), 1)


class AnalysisTest(unittest.TestCase):
    def test_change_percent(self):
        self.assertAlmostEqual(change_percent(80, 100), 25)
        self.assertIsNone(change_percent(0, 100))
        self.assertIsNone(change_percent(None, 100))

    def test_plateau_rule(self):
        cases = [
            ([70, 71, 72], UNKNOWN), ([76, 74, 75, 76], PLATEAU), ([76, 74, 75, 77], PROGRESS),
            ([70, 80, 75, 76, 80], PLATEAU), ([70, 71, 72, 73], PROGRESS), ([], UNKNOWN),
        ]
        for values, expected in cases:
            with self.subTest(values=values):
                self.assertEqual(plateau_status(values), expected)

    def test_same_day_counts_once_and_bases_are_separate(self):
        entries = [make_entry(1), make_entry(1, 65), make_entry(2), make_entry(2, 20, load_type="per_hand")]
        rows = overview(entries)
        self.assertEqual([row["basis"] for row in rows], ["總重", "單手"])
        self.assertEqual(rows[0]["days"], 2)
        self.assertEqual(rows[0]["status"], UNKNOWN)

    def test_compare(self):
        history = [make_entry(1, 50), make_entry(8, 60, sets=4), make_entry(20, 99)]
        lines, plateaus = compare_with_history([make_entry(15, 60, sets=5)], history)
        self.assertIn("2026-11-08", lines[0])
        self.assertIn("增加 25.0%", lines[0])
        self.assertIn("估算 1RM（總重）同樣是 76.0 kg", lines[0])
        self.assertNotIn("99", lines[0])
        self.assertEqual(plateaus, [])

    def test_compare_finds_plateau_without_counting_saved_entry_twice(self):
        days = [make_entry(day) for day in (1, 8, 15, 22)]
        for history in (days, days[:-1]):
            lines, plateaus = compare_with_history([days[-1]], history)
            self.assertEqual(plateaus, ["臥推"])
            self.assertIn("訓練量同樣是", lines[0])

    def test_compare_without_usable_history(self):
        self.assertIn("沒有更早的紀錄", compare_with_history([make_entry(1)], [make_entry(1)])[0][0])
        lines, _ = compare_with_history([make_entry(8)], [make_entry(1, sets=None, reps=None)])
        self.assertIn("無法比較", lines[0])


class ChartTest(unittest.TestCase):
    def test_every_sample_exercise_can_be_drawn(self):
        entries = load_log(SAMPLE_LOG)
        for row in overview(entries):
            with self.subTest(exercise=row["exercise"]):
                figure = trend_chart(entries, row["exercise"])
                self.assertEqual(len(figure.axes), 2)
        self.assertIsNone(trend_chart(entries, "不存在"))

    def test_sample_shows_every_status(self):
        self.assertEqual({row["status"] for row in overview(load_log(SAMPLE_LOG))}, {PLATEAU, PROGRESS, UNKNOWN})


class AppHistoryTest(TemporaryLog):
    def setUp(self):
        super().setUp()
        patcher = patch("app.PRIVATE_LOG", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.rows = entries_to_rows([make_entry(1)])

    def test_public_mode_never_uses_private_log(self):
        self.assertEqual(app.log_path(app.MY_LOG, False), SAMPLE_LOG)
        before = SAMPLE_LOG.read_bytes()
        self.assertIn("不能儲存", app.on_save(self.rows, app.MY_LOG, False))
        self.assertIn("不能修改", app.on_edit_history(self.rows, app.MY_LOG, log_version(SAMPLE_LOG), False)[1])
        self.assertEqual(SAMPLE_LOG.read_bytes(), before)
        self.assertFalse(self.path.exists())

    def test_trial_log_is_separate_from_private_log(self):
        trial = self.path.with_name("trial.csv")
        with patch("app.TRIAL_LOG", trial):
            self.assertIn("已儲存 1 筆", app.on_save(self.rows, app.TRIAL, False))
            loaded = app.on_load_history(app.TRIAL, None, False)
            self.assertEqual(loaded[4], self.rows)
            self.assertEqual(app.report_dates(app.TRIAL, False), ["2026-11-01"])
            self.rows[0][2] = "65"
            self.assertTrue(app.on_edit_history(self.rows, app.TRIAL, loaded[5], False)[0])
            # 其他人在載入後改過時，不可以覆寫。
            self.assertFalse(app.on_edit_history(self.rows, app.TRIAL, loaded[5], False)[0])
            self.assertEqual(load_log(trial)[0]["weight"], 65)
        self.assertFalse(self.path.exists())

    def test_public_app_cannot_enable_private_log(self):
        with self.assertRaises(ValueError):
            app.build_app(allow_private=True, allow_trial=True)

    def test_simultaneous_saves_keep_every_entry(self):
        threads = [threading.Thread(target=add_entries, args=(self.path, [make_entry(day)])) for day in range(1, 21)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(load_log(self.path)), 20)

    def test_sample_is_read_only_in_local_mode(self):
        self.assertIn("不能儲存", app.on_save(self.rows, app.SAMPLE, True))

    def test_save_load_and_edit(self):
        self.assertIn("還沒有", app.on_load_history(app.MY_LOG, None, True)[0])
        self.assertIn("已儲存 1 筆", app.on_save(self.rows, app.MY_LOG, True))
        loaded = app.on_load_history(app.MY_LOG, None, True)
        self.assertEqual(loaded[4], self.rows)
        self.rows[0][2] = "65"
        self.assertTrue(app.on_edit_history([*self.rows, [""] * 10], app.MY_LOG, loaded[5], True)[0])
        self.assertFalse(app.on_edit_history(self.rows, app.MY_LOG, loaded[5], True)[0])  # 版本已經過期
        self.assertEqual(load_log(self.path)[0]["weight"], 65)

    def test_private_access_is_off_by_default(self):
        def choices(demo):
            return [c.choices for c in demo.blocks.values() if getattr(c, "label", "") == "資料來源"][0]

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)  # Gradio 沒有啟動伺服器時的提醒
            self.assertEqual(len(choices(app.build_app())), 1)
            self.assertEqual(len(choices(app.build_app(allow_private=True))), 2)
            trial = [value for _, value in choices(app.build_app(allow_trial=True))]
            self.assertEqual(trial, [app.TRIAL, app.SAMPLE])  # 公開網址沒有「我的紀錄」
            gc.collect()


if __name__ == "__main__":
    unittest.main()
