"""分析歷史紀錄：各動作的變化、與上次比較，以及停滯判斷（AGENTS.md 第 5.6 節）。

數值都由 calculator.py 計算，這裡只負責整理與比較。
"""

from datetime import date, timedelta

from src.calculator import change_percent, format_kg, summarize, total_volume

MIN_DAYS = 4
RECENT_DAYS = 3
WEEK_DAYS = 7

PLATEAU = "可能停滯"
PROGRESS = "有進步"
UNKNOWN = "資料不足"
PLATEAU_RULE = (
    f"同一動作至少有 {MIN_DAYS} 次可估算 1RM 的訓練日，而且最近 {RECENT_DAYS} 次都沒有超過先前的最佳成績時，"
    f"標示為「{PLATEAU}」。這是本專案自訂的規則，不是醫學或運動科學標準。"
)


def exercise_history(entries):
    """回傳 {動作: [每個訓練日的總計]}，依日期由舊到新排列。"""
    history = {}
    for group in sorted(summarize(entries), key=lambda group: group["date"]):
        history.setdefault(group["exercise"], []).append(group)
    return history


def one_rm_series(days):
    """回傳 {基準: [(日期, 當天最高 1RM)]}。單手與總重不能直接比較，因此分開。"""
    series = {}
    for day in days:
        for basis, value in day["best_1rm"].items():
            series.setdefault(basis, []).append((day["date"], value))
    return series


def plateau_status(values):
    """依序傳入各訓練日的 1RM，判斷是否可能停滯。"""
    if len(values) < MIN_DAYS:
        return UNKNOWN
    best_before = max(values[:-RECENT_DAYS])
    return PROGRESS if max(values[-RECENT_DAYS:]) > best_before else PLATEAU


def overview(entries):
    """各動作的摘要，同一動作有兩種基準時分成兩列。"""
    rows = []
    for exercise, days in exercise_history(entries).items():
        row = {"exercise": exercise, "days": len(days), "last_date": days[-1]["date"]}
        series = one_rm_series(days)
        if not series:
            rows.append({**row, "basis": None, "latest": None, "best": None, "status": UNKNOWN})
        for basis, points in series.items():
            values = [value for _, value in points]
            rows.append({**row, "basis": basis, "latest": values[-1], "best": max(values), "status": plateau_status(values)})
    return rows


def compare_with_history(entries, history):
    """將這次的紀錄與更早的紀錄比較，整理成可提供給模型的文字。

    回傳 (文字清單, 可能停滯的動作)。history 可以包含這次的紀錄，不會重複計算。
    """
    everything = history + [entry for entry in entries if entry not in history]
    lines, plateaus = [], []
    for exercise, days in exercise_history(entries).items():
        today = days[-1]
        past = [entry for entry in everything if entry["exercise"] == exercise and entry["date"] < today["date"]]
        if not past:
            lines.append(f"{exercise}：沒有更早的紀錄，無法比較")
            continue
        last = exercise_history(past)[exercise][-1]
        parts = []
        if today["complete"] and last["complete"]:
            parts.append(_change("訓練量", last["volume_kg"], today["volume_kg"]))
        for basis, value in today["best_1rm"].items():
            parts.append(_change(f"估算 1RM（{basis}）", last["best_1rm"].get(basis), value))
        parts = [part for part in parts if part]
        if not parts and today["complete"] and today["volume_kg"] is None:
            parts = ["徒手動作不計算訓練量與 1RM，無法比較數值"]
        parts = parts or ["資料不完整，無法比較這次與上次"]
        until_today = past + [entry for entry in everything if entry["exercise"] == exercise and entry["date"] == today["date"]]
        for basis, points in one_rm_series(exercise_history(until_today)[exercise]).items():
            if basis in today["best_1rm"]:
                status = plateau_status([value for _, value in points])
                reason = f"（最近 {RECENT_DAYS} 次的估算 1RM 都沒有超過先前的最佳成績）" if status == PLATEAU else ""
                parts.append(f"長期趨勢：{status}{reason}")
                if status == PLATEAU:
                    plateaus.append(exercise)
        lines.append(f"{exercise} 與上次（{last['date']}）比較：" + "；".join(parts))
    return lines, plateaus


def _change(label, old, new):
    percent = change_percent(old, new)
    if percent is None:
        return ""
    text = f"{label}從 {format_kg(old)} kg 變成 {format_kg(new)} kg"
    if format_kg(old) == format_kg(new):
        return f"{label}同樣是 {format_kg(new)} kg"
    return f"{text}，{'增加' if percent > 0 else '減少'} {abs(percent):.1f}%"


def select_days(entries, end, days=1):
    """取出到 end 為止、共 days 天的紀錄。end 為 YYYY-MM-DD。"""
    start = (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat()
    return [entry for entry in entries if start <= entry["date"] <= end]


def period_summary(entries):
    """統計一段期間的訓練天數、動作數、組數與訓練量。complete 為 False 表示有資料沒有填寫。"""
    groups = summarize(entries)
    return {
        "days": len({entry["date"] for entry in entries}),
        "exercises": len({entry["exercise"] for entry in entries}),
        "sets": sum(entry["sets"] or 0 for entry in entries),
        "volume_kg": total_volume(groups),
        "complete": all(group["complete"] for group in groups) and all(entry["sets"] is not None for entry in entries),
    }


def week_comparison(entries, end):
    """整理這 7 天與前 7 天的合計，供報告與模型使用。"""
    before = (date.fromisoformat(end) - timedelta(days=WEEK_DAYS)).isoformat()
    now, past = (period_summary(select_days(entries, day, WEEK_DAYS)) for day in (end, before))
    lines = [f"這 {WEEK_DAYS} 天（到 {end} 為止）{_describe(now)}"]
    if not past["days"]:
        lines.append(f"前 {WEEK_DAYS} 天沒有紀錄，無法比較")
        return lines
    lines.append(f"前 {WEEK_DAYS} 天（到 {before} 為止）{_describe(past)}")
    change = _change("", past["volume_kg"], now["volume_kg"]) if now["complete"] and past["complete"] else ""
    lines.append(f"{WEEK_DAYS} 天的合計訓練量" + (change or "因為資料不完整，無法比較"))
    return lines


def _describe(summary):
    volume = "無法計算" if summary["volume_kg"] is None else f"{format_kg(summary['volume_kg'])} kg"
    missing = "" if summary["complete"] else "，有資料沒有填寫，實際可能更高"
    return f"訓練了 {summary['days']} 天，共 {summary['sets']} 組，合計訓練量 {volume}{missing}"
