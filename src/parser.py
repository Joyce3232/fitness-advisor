"""自然語言解析與檢查 1（AGENTS.md 第 4.1 與 6.1 節）。

LLM 只負責把文字轉成欄位；日期換算、動作名稱統一、合併相同的組與範圍檢查都由程式處理。
"""

import json
import re
import unicodedata
from collections import Counter
from datetime import date, timedelta

from src.calculator import LOAD_TYPES, UNITS, to_kg
from src.llm import LLMFormatError, call_llm, load_prompt

MAX_RETRIES = 2

FIELDS = (
    "date", "exercise", "weight", "unit", "load_type",
    "bar_weight_kg", "reps", "sets", "rpe", "note",
)

FIELD_NAMES = {
    "date": "日期", "exercise": "動作", "weight": "重量", "unit": "單位",
    "load_type": "重量計算方式", "bar_weight_kg": "槓重", "reps": "次數",
    "sets": "組數", "rpe": "RPE", "note": "備註",
}

# 標準名稱與其他常見說法。啞鈴與槓鈴的重量基準不同，因此視為不同動作。
EXERCISES = {
    "臥推": ["槓鈴臥推", "平板臥推", "bench press", "bench"],
    "上斜臥推": ["槓鈴上斜臥推", "incline bench press"],
    "啞鈴臥推": ["dumbbell bench press", "db bench"],
    "上斜啞鈴臥推": ["啞鈴上斜臥推"],
    "深蹲": ["槓鈴深蹲", "背蹲舉", "蹲舉", "squat", "back squat"],
    "高腳杯深蹲": ["goblet squat", "高腳杯蹲"],
    "硬舉": ["槓鈴硬舉", "傳統硬舉", "deadlift"],
    "羅馬尼亞硬舉": ["rdl", "romanian deadlift"],
    "肩推": ["槓鈴肩推", "ohp", "overhead press"],
    "啞鈴肩推": ["dumbbell shoulder press"],
    "側平舉": ["啞鈴側平舉", "lateral raise"],
    "槓鈴划船": ["俯身槓鈴划船", "barbell row"],
    "啞鈴划船": ["單手啞鈴划船", "單臂啞鈴划船", "dumbbell row"],
    "坐姿划船": ["seated row"],
    "滑輪下拉": ["高位下拉", "滑輪下拉機", "lat pulldown"],
    "引體向上": ["pull up", "pull-up", "pullup"],
    "啞鈴彎舉": ["啞鈴二頭彎舉", "dumbbell curl"],
    "腿推": ["腿推機", "leg press"],
    "腿伸展": ["腿部伸展", "leg extension"],
    "腿後勾": ["腿彎舉", "leg curl"],
    "臀推": ["槓鈴臀推", "hip thrust"],
    "弓箭步": ["弓步蹲", "lunge"],
    "伏地挺身": ["push up", "push-up", "pushup"],
    "棒式": ["平板支撐", "plank"],
}
# 沒有提到重量時，可以直接判斷為徒手的動作。
BODYWEIGHT_EXERCISES = {"引體向上", "伏地挺身", "棒式"}
_ALIASES = {
    alias.lower(): name
    for name, aliases in EXERCISES.items()
    for alias in [name, *aliases]
}

# 組間休息不是訓練資料，比對數字時要先排除，例如「休息 10 秒」、「rest 90s」。
_REST = re.compile(r"(?:休息?|rest)[^\d\n]{0,6}\d+(?:\.\d+)?(?:\s*[-~到至]\s*\d+)?\s*(?:秒|分鐘?(?:\s*\d+\s*秒)?|sec|min|s\b|m\b)", re.IGNORECASE)
_DATE = re.compile(r"(?:\d{4}\s*[-/.年]\s*)?\d{1,2}\s*[/月]\s*\d{1,2}")
# 訓練機的動作方向。方向不同時，使用的肌肉與重量也不同，所以視為不同動作。左右側是同一個動作，不拆開。
_DIRECTIONS = {"前後", "前側", "後側", "內側", "外側", "向前", "向後", "向內", "向外"}
_UNIT = r"(?:kgs?|公斤|千克|lbs?|磅|pounds?|斤)"
_TIMES_NUMBER = re.compile(rf"[*x×]\s*\d+(?:\.\d+)?(?![\d.]|\s*{_UNIT})", re.IGNORECASE)  # 「20kg*15」的 15 是次數
_CHINESE_DIGITS = "零一二三四五六七八九"


class ParseError(Exception):
    """重做後仍然無法取得正確格式。訊息可以直接顯示給使用者。"""


def parse_text(text, today=None, model=None, call=call_llm, used=None):
    """將訓練文字解析成紀錄。

    回傳 (entries, issues)。issues 是需要請使用者確認的項目，格式為
    {"index": 第幾筆（從 0 開始）, "field": 欄位, "message": 說明}；
    與整段文字有關的項目，index 與 field 為 None。
    格式錯誤或漏掉原文的數字時，最多自動重做 MAX_RETRIES 次，格式仍然錯誤則丟出 ParseError。
    used 可傳入 list，用來記錄實際使用的模型。
    """
    if not text or not text.strip():
        raise ParseError("請先輸入訓練紀錄。")

    # 用 replace 而不用 format，因為 prompt 裡有 JSON 的大括號。
    system = load_prompt("parse").replace("{exercises}", "、".join(EXERCISES))
    record = f"<record>\n{text.strip()}\n</record>"
    options = {"model": model} if model else {}
    if used is not None:
        options["used"] = used

    user = record
    for attempt in range(MAX_RETRIES + 1):
        try:
            reply = call(system, user, json_mode=True, **options)
            raw_entries, errors = check_format(reply)
        except LLMFormatError:
            raw_entries, errors = [], ["不是正確的 JSON"]
        if not errors:
            lost = find_lost_numbers(text, raw_entries)
            guessed = find_guessed_sets(text, raw_entries)
            # 漏掉數字或自行填寫組數時重做；次數用完後保留結果，改為提醒使用者。
            if not (lost or guessed) or attempt == MAX_RETRIES:
                # 不知道就留空：單位如果是模型猜的，改為 null，由使用者補上。
                for entry in raw_entries:
                    if entry["unit"] and entry["weight"] is not None and unit_is_guessed(text, entry["weight"]):
                        entry["unit"] = None
                return _finish(raw_entries, lost, today or date.today(), guessed)
            if lost:
                errors.append(f"原文中的數字 {'、'.join(lost)} 沒有完整出現在輸出中，請確認每一組都有輸出")
            errors += [f"第 {index + 1} 筆：原文沒有寫 {raw_entries[index]['sets']} 組，請依照原文一組輸出一筆，sets 填 1，不要合併"
                       for index in guessed]
        user = f"{record}\n\n上次的輸出有以下錯誤，請修正後重新輸出完整 JSON：\n" + "\n".join(
            f"- {error}" for error in errors
        )
    raise ParseError("解析結果的格式未通過檢查：" + "；".join(errors))


def check_format(reply):
    """檢查 JSON、欄位與型別。回傳 (entries, errors)，errors 為空代表通過。"""
    try:
        data = json.loads(reply)
    except (TypeError, ValueError):
        return [], ["不是正確的 JSON"]
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [], ["最外層必須是包含 entries 陣列的物件"]

    errors = []
    for number, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            errors.append(f"第 {number} 筆不是物件")
            continue
        missing = [name for name in FIELDS if name not in entry]
        extra = [name for name in entry if name not in FIELDS]
        if missing or extra:
            errors.append(f"第 {number} 筆的欄位不正確（缺少：{missing}，多餘：{extra}）")
            continue
        errors += [f"第 {number} 筆：{error}" for error in _check_types(entry)]
    return entries, errors


def _check_types(entry):
    errors = []
    if not isinstance(entry["exercise"], str) or not entry["exercise"].strip():
        errors.append("exercise 必須是文字")
    if not isinstance(entry["note"], str):
        errors.append("note 必須是文字，沒有時填空字串")
    if entry["date"] is not None and not isinstance(entry["date"], str):
        errors.append("date 必須是文字或 null")
    for name, allowed in (("unit", UNITS), ("load_type", LOAD_TYPES)):
        if entry[name] is not None and entry[name] not in allowed:
            errors.append(f"{name} 只能是 {'、'.join(allowed)} 或 null")
    for name in ("weight", "bar_weight_kg", "rpe"):
        if entry[name] is not None and not _is_number(entry[name]):
            errors.append(f"{name} 必須是數字或 null")
    for name in ("reps", "sets"):
        if entry[name] is not None and (not _is_number(entry[name]) or isinstance(entry[name], float)):
            errors.append(f"{name} 必須是整數或 null")
    if entry["bar_weight_kg"] is not None and entry["load_type"] != "per_side":
        errors.append("bar_weight_kg 只能用於 load_type 為 per_side 的資料")
    return errors


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def find_lost_numbers(text, raw_entries):
    """找出原文有、但解析結果沒有的數字，用來發現漏掉的組。只檢查阿拉伯數字。"""
    if not raw_entries:
        return []  # 沒有訓練內容時不需要比對
    output = Counter()
    for entry in raw_entries:
        output += _count_numbers(" ".join(str(entry[name]) for name in FIELDS))
    lost = _count_numbers(text) - output
    return [f"{value:g}" for value in lost.elements()]


def find_guessed_sets(text, raw_entries):
    """找出組數大於 1、但原文沒有寫出該組數的資料，可能是模型自行合併或多算。回傳第幾筆（從 0 開始）。"""
    text = _DATE.sub(" ", _REST.sub(" ", unicodedata.normalize("NFKC", text)))
    numbers = _count_numbers(text)
    return [index for index, entry in enumerate(raw_entries)
            if (entry["sets"] or 0) > 1 and not numbers[float(entry["sets"])]
            and not any(word in text for word in _chinese_numbers(entry["sets"]))]


def unit_is_guessed(text, weight):
    """原文有這個重量，但寫出它的每一行都沒有單位時，代表單位是模型猜的。"""
    lines = unicodedata.normalize("NFKC", text).splitlines()
    has_unit = [bool(re.search(_UNIT, line, re.IGNORECASE)) for line in lines]
    # 單獨寫出單位的標題適用於整份紀錄，例如「重量 (kg)」。
    if any(unit and not re.search(r"\d", line) for unit, line in zip(has_unit, lines)):
        return False
    found = [unit for unit, line in zip(has_unit, lines) if _count_numbers(_TIMES_NUMBER.sub(" ", line))[float(weight)]]
    return bool(found) and not any(found)


def _chinese_numbers(value):
    """1～99 的中文寫法，例如 2 為「二」或「兩」，12 為「十二」。"""
    tens, ones = divmod(value, 10)
    if tens > 9:
        return []
    word = ("" if tens == 0 else "十" if tens == 1 else _CHINESE_DIGITS[tens] + "十") + (_CHINESE_DIGITS[ones] if ones else "")
    return [word, "兩"] if value == 2 else [word]


def _count_numbers(text):
    text = _REST.sub(" ", unicodedata.normalize("NFKC", text))
    return Counter(float(value) for value in re.findall(r"\d+(?:\.\d+)?", text))


def _finish(raw_entries, lost, today, guessed=()):
    """統一名稱、換算日期並合併相同的組，再找出需要確認的項目。"""
    entries = []
    unknown_dates = {}
    guessed_rows = set()
    for number, raw in enumerate(raw_entries):
        entry = {name: raw[name] for name in FIELDS}
        entry["exercise"] = normalize_exercise(entry["exercise"])
        entry["exercise"], entry["note"] = split_direction(entry["exercise"], entry["note"])
        entry["date"] = resolve_date(raw["date"], today)

        if (entry["exercise"] in BODYWEIGHT_EXERCISES
                and entry["weight"] is None and entry["load_type"] is None):
            entry["load_type"] = "bodyweight"

        # 相鄰兩筆除了組數以外都相同時，由程式加總組數。
        if entries and _same_except_sets(entries[-1], entry):
            entries[-1]["sets"] += entry["sets"]
            if number in guessed:
                guessed_rows.add(len(entries) - 1)
            continue
        if number in guessed:
            guessed_rows.add(len(entries))
        if raw["date"] and entry["date"] is None:
            unknown_dates[len(entries)] = raw["date"]
        entries.append(entry)

    issues = []
    if lost:
        issues.append(_issue(None, None, f"原文中的數字 {'、'.join(lost)} 沒有出現在表格中，可能有漏掉的資料"))
    for index, entry in enumerate(entries):
        if index in unknown_dates:
            issues.append(_issue(index, "date", f"無法判斷日期「{unknown_dates[index]}」，請手動填寫"))
        if index in guessed_rows:
            issues.append(_issue(index, "sets", "原文沒有直接寫出組數，請確認組數是否正確"))
        issues += check_values(entry, index)
    return entries, issues


def _same_except_sets(first, second):
    if first["sets"] is None or second["sets"] is None:
        return False
    return all(first[name] == second[name] for name in FIELDS if name != "sets")


def normalize_exercise(name):
    """將常見說法統一成標準名稱；不在對照表中的名稱保留原文。"""
    name = re.sub(r"\s+", " ", name).strip(" :：")
    if name.lower() in _ALIASES:
        return _ALIASES[name.lower()]
    # 模型有時會把重量的說法寫進名稱，例如「深蹲單邊」。
    shorter = re.sub(r"^(單邊|單手)|(單邊|單手)$", "", name).strip()
    return _ALIASES.get(shorter.lower(), name)


def split_direction(exercise, note):
    """把備註中的動作方向移到動作名稱，例如「臀部訓練機」與「內側」合併成「臀部訓練機（內側）」。

    只處理單獨寫出的方向，「膝蓋內側痛」這類描述會完整保留在備註。
    """
    parts = [part.strip() for part in re.split(r"[,，、;；]", note)]
    found = [part for part in parts if part in _DIRECTIONS]
    if len(found) != 1:
        return exercise, note.strip()
    if found[0] not in exercise:
        exercise = f"{exercise}（{found[0]}）"
    return exercise, "，".join(part for part in parts if part and part != found[0])


def resolve_date(value, today):
    """將日期說法換算成 YYYY-MM-DD；沒有提供或無法判斷時回傳 None。"""
    if not value:
        return None
    text = value.strip()
    days_ago = {"今天": 0, "今日": 0, "昨天": 1, "昨日": 1, "昨晚": 1, "前天": 2}
    if text in days_ago:
        return (today - timedelta(days=days_ago[text])).isoformat()

    match = re.fullmatch(r"(?:(\d{4})[-/.年])?(\d{1,2})[-/.月](\d{1,2})[日號]?", text)
    if not match:
        return None
    year, month, day = match.groups()
    try:
        result = date(int(year or today.year), int(month), int(day))
        # 沒寫年份又是未來的日期，代表是去年的紀錄。
        if not year and result > today:
            result = result.replace(year=today.year - 1)
    except ValueError:
        return None
    return result.isoformat()


def check_values(entry, index=0):
    """找出缺少或超出範圍的資料，只提醒使用者，不自動修改。"""
    needed = ["reps", "sets"]
    if entry["load_type"] != "bodyweight":
        needed += ["weight", "unit", "load_type"]
    elif entry["weight"] is not None:
        needed.append("unit")
    if entry["load_type"] == "per_side":
        needed.append("bar_weight_kg")
    issues = [
        _issue(index, name, f"缺少{FIELD_NAMES[name]}")
        for name in FIELDS
        if name in needed and entry[name] is None
    ]

    if entry["weight"] is not None:
        # 單位未知時先以公斤檢查，單位本身已列為缺少的欄位。
        if not 0 <= to_kg(entry["weight"], entry["unit"] or "kg") <= 500:
            issues.append(_issue(index, "weight", "重量應介於 0～500 公斤"))
    ranges = {"bar_weight_kg": (0, 500), "reps": (1, 100), "sets": (1, 20), "rpe": (1, 10)}
    for name, (low, high) in ranges.items():
        if entry[name] is not None and not low <= entry[name] <= high:
            issues.append(_issue(index, name, f"{FIELD_NAMES[name]}應介於 {low}～{high}"))
    return issues


def _issue(index, field, message):
    return {"index": index, "field": field, "message": message}
