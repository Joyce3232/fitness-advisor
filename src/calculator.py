"""計算模組：單位換算、訓練量（Volume）與估算 1RM。

規則定義在 AGENTS.md 第 5 節。所有公式只寫在這個檔案，不使用 LLM。
計算過程不四捨五入，只有顯示時才用 format_kg() 取到小數點後一位。
"""

LB_TO_KG = 0.45359237
MAX_REPS_FOR_1RM = 12

UNITS = ("kg", "lb")
LOAD_TYPES = ("total", "per_hand", "per_side", "bodyweight")


def to_kg(weight, unit):
    """將重量換算成公斤。"""
    if unit not in UNITS:
        raise ValueError(f"不支援的重量單位：{unit}")
    return weight * LB_TO_KG if unit == "lb" else weight


def estimate_1rm(weight_kg, reps):
    """以 Epley 公式估算 1RM；次數超過 12 下時不估算，回傳 None。"""
    if reps == 1:
        return weight_kg
    if reps > MAX_REPS_FOR_1RM:
        return None
    return weight_kg * (1 + reps / 30)


def percent_of_1rm(weight_kg, one_rm_kg):
    """計算重量佔估算 1RM 的百分比；無法計算時回傳 None。"""
    if weight_kg is None or not one_rm_kg:
        return None
    return weight_kg / one_rm_kg * 100


def change_percent(old, new):
    """計算從 old 到 new 的變化百分比；無法計算時回傳 None。"""
    if new is None or not old:
        return None
    return (new - old) / old * 100


def next_reps(reps):
    """重量不變時，下次每組可以嘗試的次數範圍：比這次多 1～2 下（專案自訂的保守規則）。"""
    return reps + 1, reps + 2


# doc_001（美國運動醫學會 2009）：能比目標次數多做 1～2 下時，再增加 2～10% 的重量。
WEIGHT_STEP = (0.02, 0.10)


def ready_to_add_weight(reps, target_reps):
    """有設定目標次數，而且這次比目標多做至少 1 下時，下次可以加重。"""
    return target_reps is not None and reps is not None and reps >= target_reps + 1


def next_weight(entry):
    """下次重量的範圍（增加 2～10%），單位與計算方式和紀錄相同；無法計算時回傳 None。

    per_side 以含槓總重增加 2～10%，再換回單邊槓片的重量；徒手動作不計算。
    """
    weight, unit, load_type = entry["weight"], entry["unit"], entry["load_type"]
    if weight is None or unit not in UNITS or load_type in (None, "bodyweight"):
        return None
    if load_type == "per_side":
        bar = entry["bar_weight_kg"]
        if bar is None:
            return None
        total = to_kg(weight, unit) * 2 + bar
        return tuple((total * (1 + step) - bar) / 2 / to_kg(1, unit) for step in WEIGHT_STEP)
    return tuple(weight * (1 + step) for step in WEIGHT_STEP)


def calculate_entry(entry):
    """計算一筆訓練紀錄。

    回傳的欄位：
        volume_kg   訓練量，無法計算時為 None
        e1rm_kg     估算 1RM，無法或不適合估算時為 None
        e1rm_basis  1RM 的基準：「單手」或「總重」
        base_kg     估算 1RM 時使用的重量（單手或含槓總重）
        missing     缺少的欄位名稱，需要請使用者補充
        note        沒有估算 1RM 的原因
    """
    _validate(entry)
    result = {
        "volume_kg": None,
        "e1rm_kg": None,
        "e1rm_basis": None,
        "base_kg": None,
        "missing": [],
        "note": "",
    }

    load_type = entry.get("load_type")
    if load_type == "bodyweight":
        result["note"] = "徒手動作不計算訓練量與 1RM"
        return result

    needed = ["weight", "unit", "load_type", "reps", "sets"]
    if load_type == "per_side":
        needed.append("bar_weight_kg")
    result["missing"] = [name for name in needed if entry.get(name) is None]

    # 只缺組數時，仍然可以估算 1RM；缺少其他欄位就無法計算。
    if any(name != "sets" for name in result["missing"]):
        return result

    weight_kg = to_kg(entry["weight"], entry["unit"])
    reps = entry["reps"]

    if load_type == "per_hand":
        load_kg = weight_kg * 2
        base_1rm_kg = weight_kg
        result["e1rm_basis"] = "單手"
    elif load_type == "per_side":
        load_kg = weight_kg * 2 + entry["bar_weight_kg"]
        base_1rm_kg = load_kg
        result["e1rm_basis"] = "總重"
    else:
        load_kg = weight_kg
        base_1rm_kg = load_kg
        result["e1rm_basis"] = "總重"

    result["base_kg"] = base_1rm_kg
    result["e1rm_kg"] = estimate_1rm(base_1rm_kg, reps)
    if result["e1rm_kg"] is None:
        result["note"] = f"次數超過 {MAX_REPS_FOR_1RM} 下，不估算 1RM"

    if entry.get("sets") is not None:
        result["volume_kg"] = load_kg * reps * entry["sets"]
    return result


def summarize(entries):
    """依日期與動作合併紀錄，計算總訓練量與當天最高的估算 1RM。

    單手與總重的 1RM 不能直接比較，因此 best_1rm 依基準分開，
    例如 {"總重": 76.0}。complete 為 False 表示有資料缺漏，訓練量可能偏低。
    """
    groups = {}
    for entry in entries:
        key = (entry.get("date"), entry.get("exercise"))
        group = groups.setdefault(key, {
            "date": key[0],
            "exercise": key[1],
            "volume_kg": None,
            "best_1rm": {},
            "complete": True,
        })
        result = calculate_entry(entry)

        if result["volume_kg"] is not None:
            group["volume_kg"] = (group["volume_kg"] or 0) + result["volume_kg"]
        if result["e1rm_kg"] is not None:
            basis = result["e1rm_basis"]
            previous = group["best_1rm"].get(basis, 0)
            group["best_1rm"][basis] = max(previous, result["e1rm_kg"])
        if result["missing"]:
            group["complete"] = False
    return list(groups.values())


def total_by_date(groups):
    """將 summarize() 的結果依日期加總，得到每天所有動作的合計訓練量。

    無法計算的動作不列入；included 與 count 分別是列入的動作數與當天的動作總數。
    """
    totals = {}
    for group in groups:
        total = totals.setdefault(group["date"], {
            "date": group["date"], "volume_kg": None, "included": 0, "count": 0, "complete": True,
        })
        total["count"] += 1
        total["complete"] = total["complete"] and group["complete"]
        if group["volume_kg"] is not None:
            total["volume_kg"] = (total["volume_kg"] or 0) + group["volume_kg"]
            total["included"] += 1
    return list(totals.values())


def total_volume(groups):
    """加總多個訓練日的訓練量；全部都無法計算時回傳 None。"""
    volumes = [group["volume_kg"] for group in groups if group["volume_kg"] is not None]
    return sum(volumes) if volumes else None


def format_kg(value):
    """將數值轉成顯示用文字，取到小數點後一位。"""
    return "—" if value is None else f"{value:.1f}"


def _validate(entry):
    """檢查已填寫的欄位是否能用於計算；None 代表未提供，不算錯誤。"""
    if entry.get("unit") is not None and entry["unit"] not in UNITS:
        raise ValueError(f"不支援的重量單位：{entry['unit']}")
    if entry.get("load_type") is not None and entry["load_type"] not in LOAD_TYPES:
        raise ValueError(f"不支援的重量計算方式：{entry['load_type']}")
    for name in ("weight", "bar_weight_kg"):
        value = entry.get(name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value >= 0:
            raise ValueError(f"{name} 必須是 0 以上的數字：{value!r}")
    for name in ("reps", "sets"):
        value = entry.get(name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} 必須是 1 以上的整數：{value!r}")
