"""確認表格與訓練紀錄之間的轉換，以及計算結果的顯示格式。

表格中的每一格都是文字，空白代表沒有提供。公式在 calculator.py，這裡只負責轉換。
"""

import math

from src.analysis import overview
from src.calculator import calculate_entry, format_kg, summarize, total_by_date
from src.parser import FIELD_NAMES, FIELDS, check_values, normalize_exercise, resolve_date

HEADERS = ["日期", "動作", "重量", "單位", "重量計算方式", "槓重 (kg)", "次數", "組數", "RPE", "備註"]
LOAD_LABELS = {"total": "總重", "per_hand": "單手", "per_side": "單邊", "bodyweight": "徒手"}
_LOAD_VALUES = {label: value for value, label in LOAD_LABELS.items()}
_UNIT_VALUES = {"kg": "kg", "公斤": "kg", "lb": "lb", "lbs": "lb", "磅": "lb"}

RESULT_HEADERS = ["日期", "動作", "估算 1RM (kg)", "1RM 基準", "訓練量 (kg)", "說明"]
OVERVIEW_HEADERS = ["動作", "訓練日數", "最近日期", "1RM 基準", "最近 1RM (kg)", "最佳 1RM (kg)", "狀態"]
SUMMARY_HEADERS = ["日期", "動作", "總訓練量 (kg)", "當天最高 1RM (kg)", "說明"]


def entries_to_rows(entries):
    """將解析結果轉成表格內容。"""
    rows = []
    for entry in entries:
        row = [_to_text(entry[name]) for name in FIELDS]
        row[FIELDS.index("load_type")] = LOAD_LABELS.get(entry["load_type"], "")
        rows.append(row)
    return rows


def rows_to_entries(rows, today):
    """將使用者確認後的表格轉回訓練紀錄。

    回傳 (entries, errors, missing)。errors 是必須先修正才能計算的問題；
    missing 是缺少的資料，仍可計算，但部分結果會留空。完全空白的列會略過。
    """
    entries, errors, missing = [], [], []
    # 畫面的表格會包含欄位名稱。右鍵選單可以增刪欄位，因此要確認名稱與順序，避免資料錯位。
    columns_changed = False
    if hasattr(rows, "columns"):
        columns_changed = [str(name) for name in rows.columns] != HEADERS
        rows = rows.values.tolist()
    if columns_changed or any(len(row) != len(FIELDS) for row in rows):
        return [], ["表格的欄位被新增、刪除或改名，請重新載入或重新解析"], []
    for number, row in enumerate(rows, start=1):
        cells = {name: _to_text(value).strip() for name, value in zip(FIELDS, row)}
        if not any(cells.values()):
            continue

        entry, row_errors = _convert_row(cells, today)
        if not row_errors:
            for issue in check_values(entry):
                target = missing if entry[issue["field"]] is None else row_errors
                message = issue["message"]
                target.append(message if target is row_errors else f"第 {number} 列：{message}")
        errors += [f"第 {number} 列：{error}" for error in row_errors]
        entries.append(entry)
    return entries, errors, missing


def _convert_row(cells, today):
    errors = []
    entry = {"exercise": normalize_exercise(cells["exercise"]), "note": cells["note"]}
    if not entry["exercise"]:
        errors.append("請填寫動作")

    entry["date"] = resolve_date(cells["date"], today)
    if entry["date"] is None:
        errors.append("請填寫正確的日期，例如 2026-12-13")

    for name in ("weight", "bar_weight_kg", "rpe"):
        entry[name], error = _to_number(cells[name], FIELD_NAMES[name])
        errors += error
    for name in ("reps", "sets"):
        value, error = _to_number(cells[name], FIELD_NAMES[name])
        if value is not None and value != int(value):
            value, error = None, [f"{FIELD_NAMES[name]}必須是整數"]
        entry[name] = None if value is None else int(value)
        errors += error

    entry["unit"] = _UNIT_VALUES.get(cells["unit"].lower())
    if cells["unit"] and entry["unit"] is None:
        errors.append("單位只能填 kg 或 lb")
    entry["load_type"] = _LOAD_VALUES.get(cells["load_type"])
    if cells["load_type"] and entry["load_type"] is None:
        errors.append(f"重量計算方式只能填{'、'.join(_LOAD_VALUES)}")
    if entry["bar_weight_kg"] is not None and entry["load_type"] != "per_side":
        errors.append("只有重量計算方式為「單邊」時才需要填槓重")
    return entry, errors


def _to_number(text, label):
    if not text:
        return None, []
    try:
        value = float(text)
    except ValueError:
        return None, [f"{label}必須是數字"]
    if not math.isfinite(value):
        return None, [f"{label}必須是數字"]
    return value, []


def _to_text(value):
    """None 與表格中的空值顯示為空白；60.0 顯示為 60。"""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def overview_rows(entries):
    """歷史紀錄中各動作的摘要。"""
    return [
        [row["exercise"], row["days"], row["last_date"], row["basis"] or "—",
         format_kg(row["latest"]), format_kg(row["best"]), row["status"]]
        for row in overview(entries)
    ]


def result_rows(entries):
    """每筆紀錄的計算結果。"""
    rows = []
    for entry in entries:
        result = calculate_entry(entry)
        notes = [result["note"]] if result["note"] else []
        if result["missing"]:
            notes.append("缺少" + "、".join(FIELD_NAMES[name] for name in result["missing"]))
        rows.append([
            entry["date"], entry["exercise"], format_kg(result["e1rm_kg"]),
            result["e1rm_basis"] if result["e1rm_kg"] is not None else "—",
            format_kg(result["volume_kg"]), "；".join(notes),
        ])
    return rows


def summary_rows(entries):
    """依日期與動作合併的結果，最後加上每天所有動作的合計。"""
    rows = []
    groups = summarize(entries)
    for group in groups:
        best = "、".join(f"{format_kg(value)}（{basis}）" for basis, value in group["best_1rm"].items())
        note = "" if group["complete"] else "部分資料缺漏，訓練量可能偏低"
        rows.append([group["date"], group["exercise"], format_kg(group["volume_kg"]), best or "—", note])
    for total in total_by_date(groups):
        notes = []
        if not total["complete"]:
            notes.append("部分資料缺漏，訓練量可能偏低")
        if total["included"] < total["count"]:
            notes.append(f"{total['count']} 個動作中，有 {total['included']} 個可計算訓練量")
        rows.append([total["date"], "合計", format_kg(total["volume_kg"]), "—", "；".join(notes)])
    return rows
