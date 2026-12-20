"""安全判斷與檢查 2：引用、數字、動作、安全與完整性（AGENTS.md 第 6.2 與 8 節）。

全部以固定規則與關鍵字判斷，不呼叫模型。規則寧可多提醒，也不要漏掉風險。
"""

import re
import unicodedata

from src.parser import EXERCISES

SECTIONS = ("本次表現", "訓練建議", "安全提醒")

SEVERE_MESSAGE = (
    "## ⚠️ 請先停止運動並立即就醫\n\n"
    "你提到「{words}」，這可能是需要緊急處理的症狀，所以這次**不提供訓練建議**。\n\n"
    "- 症狀正在發生、突然出現，或無法確定原因時，請立即撥打 **119**，等待救護車，不要自行開車就醫。\n"
    "- 症狀已經消失，也請先就醫檢查，取得醫師同意後再恢復訓練。\n\n"
    "這是程式依文字判斷的結果，不是診斷。如果文字寫錯了，修正後可以重新產生。"
)

# ---------- 風險判斷 ----------

_CHEST_LINK = (
    "(?:口|部|前|腔|骨|中央|左側|右側|左邊|右邊|裡面|有點|有些|有一點|一直|很|好|非常|突然|忽然|一陣|"
    "感覺|感到|覺得|會|開始|隱隱|微微|作|刺|疼|劇|抽|絞|悶|在|還|又|也)*"
)
# 「胸推」是動作、「胸肌」是肌肉，不當成嚴重症狀；胸肌痛仍會啟動安全模式。
_SEVERE = [
    rf"胸(?!肌|大肌|推){_CHEST_LINK}(?:痛|悶)",
    r"(?:胸口|心口){link}(?:緊|沉重|壓迫|不適|不舒服|重重的)".replace("{link}", _CHEST_LINK),
    r"心臟(?:有點|很|好|突然|覺得|會)*(?:痛|絞痛|不舒服|不適)", r"心絞痛", r"心肌梗塞",
    r"呼吸(?:有點|很|非常|突然|變得|會)*困難", r"喘不過(?:氣|來)", r"吸不到(?:空)?氣", r"(?:無法|不能|沒辦法)呼吸",
    r"昏厥", r"暈厥", r"[昏暈]倒", r"[昏暈]過去", r"昏迷", r"失去意識", r"眼前(?:一片|突然)?(?:發黑|變黑|黑)",
    r"chest\s*pain", r"faint(?:ed|ing)?",
]
_CAUTION = [
    r"痛", r"疼", r"傷(?!心)", r"扭到", r"不適(?!合)", r"不舒服", r"懷孕", r"孕婦", r"孕期", r"產後", r"手術", r"開刀", r"術後",
    r"骨折", r"脫臼", r"發炎", r"[^發]炎", r"椎間盤", r"骨刺", r"骨質疏鬆", r"高血壓", r"低血壓", r"糖尿病", r"心臟",
    r"心律", r"心悸", r"氣喘(?!吁|如牛)", r"癲癇", r"中風", r"癌", r"慢性病", r"貧血", r"暈", r"噁心", r"想吐", r"嘔吐",
    r"冒?冷汗", r"呼吸急促", r"麻(?!煩)", r"腫", r"pain", r"injur",
]
# 無法判斷是一般痠痛還是受傷，先採用保守建議，並請使用者確認。
_UNSURE = [r"[痠酸][疼痛]", r"怪怪", r"卡卡", r"緊繃", r"(?:有點|有些|很|好)緊(?!湊|張)"]

_NONE_VALUES = {"", "無", "沒有", "沒", "皆無", "都沒有", "無傷病", "none", "no", "n/a"}


def _normalize(text):
    return re.sub(r"[ \t　]+", "", unicodedata.normalize("NFKC", text or "")).lower()


def _remove_negated(text):
    """移除「沒有胸痛或頭暈」、「不會痛」這類否定的說法。「有沒有」是疑問，不移除。"""
    symptom = "(?:" + "|".join(_SEVERE + _UNSURE + _CAUTION) + "|病)+"
    middle = "(?:任何|什麼|受|舊|出現|發生|感到|感覺|覺得|明顯|特別|再|過|曾|會|有|身體|頭|肩膀|膝蓋|關節|腰|背|手腕){0,3}"
    joined = f"(?:(?:、|或|和|與|跟|及|也沒有|也沒|也無){middle}{symptom})*"
    text = re.sub(f"(?<!有)(?:並無|沒有|沒|無|未){middle}{symptom}{joined}(?:的?(?:情況|情形|症狀|問題|感覺))?", "", text)
    return re.sub(r"(?<!是)不(?:太|會|再|覺得|感到){0,2}(?:痛|暈|疼)", "", text)


def _find(patterns, text):
    """回傳符合的文字，每個短句只列一次。短句不長時列出整句，讓使用者知道是哪裡觸發。"""
    found = []
    for clause in re.split(r"[,。;!?、\n；]", text):
        match = re.search("|".join(patterns), clause)
        if match:
            found.append(clause if len(clause) <= 15 else match.group())
    return list(dict.fromkeys(found))


def assess_risk(texts, injuries="無", soreness_confirmed=False):
    """依輸入、備註與個人設定判斷風險。

    回傳的欄位：
        level    "severe"（不產生建議）、"caution"（安全模式）或 "none"
        words    觸發的文字
        session  這次的訓練是否有不適；False 代表只來自個人設定的傷病
        unsure   是否只有無法判斷的說法，需要請使用者確認
    """
    session = _remove_negated("\n".join(_normalize(text) for text in texts))
    profile = _remove_negated(_normalize(injuries))
    severe = _find(_SEVERE, session + "\n" + profile)
    if severe:
        return {"level": "severe", "words": severe, "session": True, "unsure": False}

    sore_words = _find(_UNSURE, session + "\n" + profile)
    # 痠痛等說法另外處理，移除後再找其他不適。
    session, profile = (re.sub("|".join(_UNSURE), "", text) for text in (session, profile))
    session_words, profile_words = _find(_CAUTION, session), _find(_CAUTION, profile)
    has_injury = bool(profile_words) or re.sub(r"[\W_]+", "", profile) not in _NONE_VALUES
    words = list(dict.fromkeys(session_words + profile_words))
    unsure = bool(sore_words) and not soreness_confirmed
    if words or has_injury or unsure:
        return {
            "level": "caution",
            "words": words + (sore_words if unsure else []) or ["個人設定中的傷病或需要避免的動作"],
            "session": bool(session_words) or unsure,
            "unsure": unsure and not session_words and not has_injury,
        }
    return {"level": "none", "words": [], "session": False, "unsure": False}


def severe_message(risk):
    return SEVERE_MESSAGE.format(words="、".join(risk["words"]))


def caution_message(risk):
    """安全模式的固定提醒，由程式產生，不依賴模型。"""
    if risk["level"] != "caution":
        return ""
    words = "、".join(risk["words"])
    lines = [
        f"**⚠️ 已啟動安全模式**：你提到「{words}」，所以這次不建議增加重量、次數或組數。"
        "請停止會引起不適的動作，並先諮詢醫師或物理治療師。出現胸痛、呼吸困難或昏厥時，請立即撥打 119。"
    ]
    if risk["unsure"]:
        lines.append(
            "**請確認是哪一種感覺**：一般肌肉痠痛多為悶痛或緊繃，幾天內會消退；受傷的疼痛通常集中在關節等特定部位，"
            "可能是刺痛。確定只是一般痠痛時，勾選「個人設定」中的確認選項，再重新產生建議。"
        )
    return "\n\n".join(lines)


# ---------- 檢查 2 ----------

_DOC_ID = re.compile(r"doc_?\s*(\d+)", re.IGNORECASE)


def find_doc_ids(text):
    """找出所有引用編號。[doc_001]、【doc_001】與沒有括號的寫法都會辨識。"""
    return list(dict.fromkeys(f"doc_{number}" for number in _DOC_ID.findall(text)))


_TRADITIONAL_RANGE = re.compile(r"8\s*[~\-–到至]\s*12\s*下|60\s*%?\s*[~\-–到至]\s*80\s*%")
# 「並無必須的 8～12 下範圍」是在說明 doc_003 的結論，不是拿範圍當理由。
_DENIES_RANGE = re.compile(
    r"(?:沒有|[並也]無|並非|不是)[^,]{0,6}(?:必須|必要|理想|最佳|固定|特定|唯一|一定)|不必(?:拘泥|侷限|局限|限)|不(?:侷|局)限")


def check_citations(text, docs):
    known = {doc["doc_id"] for doc in docs}
    problems = [f"引用編號 {doc_id} 不在這次的檢索結果中" for doc_id in find_doc_ids(text) if doc_id not in known]
    # 測試時發現模型常把 doc_003 提到的傳統觀念當成依據，但該文件的結論正好相反。doc_002 則有建議新手做 8～12 下。
    # 逐個短句判斷，避免前半句否定、後半句仍拿範圍當理由時漏掉。
    clauses = re.split(r"[,。;\n]", unicodedata.normalize("NFKC", text))
    if "doc_003" in text and "doc_002" not in text and any(
        _TRADITIONAL_RANGE.search(clause) and not _DENIES_RANGE.search(clause) for clause in clauses
    ):
        problems.append("doc_003 的結論是沒有理想的增肌次數區間，不可用 8～12 下或 60～80% 當作理由")
    return problems


_UNITS = {
    "%": "%", "公斤": "kg", "kg": "kg", "磅": "lb", "lb": "lb", "lbs": "lb", "組": "組", "下": "下", "次": "次",
    "天": "天", "日": "天", "週": "週", "周": "週", "個月": "月", "年": "年", "分鐘": "分鐘", "秒": "秒", "小時": "小時",
}
# 「每組 8 次」等於「8 下」，「每週 3 次」也常寫成「3 天」。
_SAME_UNITS = {"次": {"次", "下", "天"}, "下": {"下", "次"}, "天": {"天", "次"}}
_UNIT = "(?:" + "|".join(sorted(_UNITS, key=len, reverse=True)) + ")"
_DIGITS = r"\d+(?:,\d{3})*(?:\.\d+)?"
_CHINESE = "[二兩三四五六七八九十]+"
_RANGE = r"\s*(?:~|-|–|—|至|到)\s*"
# 「1RM」不是數值；「第 2 組」只是順序。
_NUMBER = re.compile(
    rf"(?<![\w.])(?<!第)(?<!第 )({_DIGITS})(?!\s*rm)(?![\d])(?:{_RANGE}({_DIGITS})(?!\s*rm))?\s*({_UNIT})?", re.IGNORECASE
)
_CHINESE_NUMBER = re.compile(rf"(?<!第)({_CHINESE})(?:{_RANGE}({_CHINESE}))?\s*({_UNIT})")


def _chinese_values(text):
    digits = {char: value for value, char in enumerate("零一二三四五六七八九")} | {"兩": 2}
    if "十" not in text:
        return [digits[char] for char in text]  # 「兩三天」代表 2 或 3 天
    tens, _, ones = text.partition("十")
    return [digits.get(tens, 1) * 10 + digits.get(ones, 0)]


def find_numbers(text):
    """找出文字中的 (數值, 單位, 原文)。範圍「8～12 下」的兩個數字都使用後面的單位。"""
    text = unicodedata.normalize("NFKC", text)
    text = _DOC_ID.sub(" ", text)
    text = re.sub(r"(?m)^\s*(?:\*\*)?\d+[.)、]\s+", "", text)  # 編號清單
    found = []
    for match in _NUMBER.finditer(text):
        unit = _UNITS.get((match[3] or "").lower())
        found += [(float(value.replace(",", "")), unit, match[0].strip()) for value in match.group(1, 2) if value]
    for match in _CHINESE_NUMBER.finditer(text):
        for value in filter(None, match.group(1, 2)):
            found += [(float(number), _UNITS[match[3]], match[0].strip()) for number in _chinese_values(value)]
    return found


def _remove_dates(text, sources):
    """移除與紀錄相同的日期，包含「12 月 13 日」與「12/13」的寫法。"""
    for year, month, day in set(re.findall(r"(\d{4})-(\d{2})-(\d{2})", sources)):
        m, d = int(month), int(day)
        text = re.sub(rf"(?:{year}\s*[-/年]\s*)?0?{m}\s*(?:[-/]\s*0?{d}(?!\d)|月\s*0?{d}\s*[日號])", "", text)
    return text


def check_numbers(text, sources):
    """每個數字都必須出現在使用者資料、計算結果或引用文件，而且單位要相同。"""
    allowed = {}
    for value, unit, _ in find_numbers(sources):
        allowed.setdefault(value, set()).add(unit)
    problems = []
    for value, unit, original in find_numbers(_remove_dates(text, sources)):
        units = allowed.get(value)
        if units is None or (unit and not units & _SAME_UNITS.get(unit, {unit})):
            problems.append(f"數字「{original}」沒有出現在紀錄、計算結果或引用文件中")
    return list(dict.fromkeys(problems))


def find_ranges(text):
    """找出「8～12 下」這類範圍，回傳 {(較小值, 較大值, 單位): 原文}。"""
    text = _DOC_ID.sub(" ", unicodedata.normalize("NFKC", text))
    found = {}
    for match in _NUMBER.finditer(text):
        if match[2]:
            low, high = (float(value.replace(",", "")) for value in match.group(1, 2))
            found[low, high, _UNITS.get((match[3] or "").lower())] = match[0].strip()
    return found


def check_ranges(text, sources):
    """範圍必須整組出現在資料中。文件寫「1 組或 3 組」時，不可合併成「1～3 組」。"""
    allowed = {(low, high) for low, high, _ in find_ranges(sources)}
    return [
        f"範圍「{original}」沒有出現在紀錄、計算結果或引用文件中，不可自己組合數字"
        for (low, high, _), original in find_ranges(_remove_dates(text, sources)).items() if (low, high) not in allowed
    ]


_CHINESE_NAMES = {
    name: standard
    for standard, aliases in EXERCISES.items()
    for name in [standard, *aliases] if not name.isascii()
}
_EXERCISE = re.compile("|".join(sorted(_CHINESE_NAMES, key=len, reverse=True)))


def check_exercises(text, sources):
    """不可加入紀錄與文件都沒有的動作。只能辨識 EXERCISES 對照表中的動作。"""
    known = {_CHINESE_NAMES[name] for name in _EXERCISE.findall(sources)}
    found = dict.fromkeys(_EXERCISE.findall(text))
    return [
        f"動作「{name}」沒有出現在紀錄或引用文件中"
        for name in found if _CHINESE_NAMES[name] not in known and name not in sources
    ]


def _exercises_in(text):
    return {_CHINESE_NAMES[name] for name in _EXERCISE.findall(text)}


def _covers(owners, name):
    """「肩推」可以用來簡稱「啞鈴肩推」，但不同的動作不能混用。"""
    return any(owner == name or owner.endswith(name) for owner in owners)


def check_performance(text, facts):
    """「本次表現」中，每個動作的日期、重量、組數、次數與 RPE 都必須是該動作自己的資料。"""
    section = _sections(text).get("本次表現", "")
    section = re.sub(r"[(（]估計只能舉起[^)）]*[)）]", "", section)  # 1RM 的名詞解釋不是訓練數字
    section = re.sub(r"[(（][^)）]*費力[^)）]*[)）]", "", section)  # RPE 的名詞解釋也不是
    lines =[(_exercises_in(line), line) for line in unicodedata.normalize("NFKC", facts).splitlines()]

    def own_lines(name):
        return "\n".join(line for names, line in lines if _covers(names, name))

    problems = []
    for sentence in re.split(r"[。;\n]", unicodedata.normalize("NFKC", section)):
        days = set()
        for month, day in re.findall(r"(?<!\d)(\d{1,2})\s*[-/月]\s*(\d{1,2})(?!\d|\s*[下組])", re.sub(r"\d{4}\s*[-/年]", "", sentence)):
            days.add((int(month), int(day)))
        for name in _exercises_in(sentence) if len(days) == 1 else ():
            own_days = {(int(m), int(d)) for m, d in re.findall(r"\d{4}-(\d{2})-(\d{2})", own_lines(name))}
            if own_days and not days <= own_days:
                problems.append(f"「{name}」不是在這個日期做的：「{sentence.strip()}」")
        # 「臥推、深蹲與肩推的 RPE 均為 8」：同一句提到的每個動作都必須有這個 RPE；沒寫動作時，核對本段所有動作。
        for found in re.finditer(r"RPE\s*(?:都|均|皆|全部?)\s*(?:為|是|在)?\s*(\d+(?:\.\d+)?)", sentence):
            value = found[1]
            names = _exercises_in(sentence[:found.start()]) or _exercises_in(section)
            for name in sorted(names):
                own = own_lines(name)
                if own and not re.search(rf"RPE {re.escape(value)}(?![\d.])", own):
                    problems.append(f"「RPE {value}」不是{name}的資料：「{sentence.strip()}」")
    current = set()
    clauses = [(number, clause) for number, sentence in enumerate(re.split(r"[。;\n]", unicodedata.normalize("NFKC", section)))
               for clause in _clauses(sentence)]
    last = None
    for number, clause in clauses:
        if number != last:
            current, last = set(), number
        names = _exercises_in(clause)
        # 沒有寫動作的短句，沿用同一句前面的動作，例如「肩推 3 組(12 kg，RPE 8)」。
        if not names and not re.search(r"合計|總|[兩三四五]項|各|分別|這", clause):
            names = current
        current = names
        if len(names) != 1:
            continue
        name = next(iter(names))
        own = own_lines(name)
        if not own:
            continue
        # 動作名稱之前的數字可能屬於前一個動作，例如「76 kg)以及深蹲 80 kg」。
        found = _EXERCISE.search(clause)
        clause = clause[found.start():] if found else clause
        known = {(value, unit) for value, unit, _ in find_numbers(own)}
        wrong = [f"{value:g} {unit}" for value, unit, _ in find_numbers(clause)
                 if unit in ("kg", "lb", "組", "下", "%") and (value, unit) not in known]
        rpe = re.findall(r"RPE\D{0,4}(\d+(?:\.\d+)?)", clause)
        wrong += [f"RPE {value}" for value in rpe if not re.search(rf"RPE {re.escape(value)}(?![\d.])", own)]
        if wrong:
            problems.append(f"「{'、'.join(wrong)}」不是{name}的資料：「{clause}」")
    return problems


_METRIC = r"訓練量|1RM"
_JOINED = re.compile(rf"(?:{_METRIC})\s*(?:與|和|及|跟|、|以及)\s*(?:估算|預估)?\s*(?:{_METRIC})")


def _metrics(text):
    """百分比前面說的是訓練量還是 1RM。「訓練量與 1RM 都增加」代表兩者都要符合，否則以最靠近的為準。"""
    if joined := _JOINED.search(text):
        return set(re.findall(_METRIC, joined[0]))
    return set(re.findall(_METRIC, text)[-1:])


_UP, _DOWN = re.compile(r"增|升|提高|成長"), re.compile(r"減|降|下滑")


def check_matching(text, facts):
    """數字雖然存在，也不可以配錯對象：檢查增減百分比的方向、數值與動作，以及各動作的下次次數。"""
    facts = unicodedata.normalize("NFKC", facts)
    changes, next_reps = {}, {}
    for line in facts.splitlines():
        names = _exercises_in(line)
        for part in line.split(";"):
            for direction, percent in re.findall(r"(增加|減少) (\d+\.\d)%", part):
                changes.setdefault(float(percent), []).append(
                    (direction, names, {n[0] for n in find_numbers(part)}, _metrics(part)))
        match = re.search(r"試每組 (\d+)~(\d+) 下", line)
        for name in names if match else ():
            next_reps.setdefault(name, set()).add((float(match[1]), float(match[2])))

    problems = []
    previous = ""
    for clause in _clauses(text):
        # 「總訓練量 5992 kg，較前 7 天增加 8.3%」要和前一個短句的訓練量或 1RM 一起核對。
        amount = re.search(r"(?:訓練量|1RM).*", previous) if re.match(r"並?(?:相?較|比|與)", clause) else None
        before = amount[0] if amount else ""
        owner = previous if amount else ""
        previous = clause
        numbers = find_numbers(f"{before},{clause}")
        start = 0
        for match in re.finditer(r"(\d+(?:\.\d+)?)\s*%", clause):
            value, names = float(match[1]), _exercises_in(clause[:match.start()]) or _exercises_in(owner)
            metrics, start = _metrics(clause[start:match.start()]), match.end()
            # 「增加 2～10% 的重量」是範圍，不是增減的結果；範圍由 check_ranges 核對。
            if value not in changes or re.search(r"\d\s*[~～-]\s*$", clause[:match.start()]):
                continue
            up, down = bool(_UP.search(clause)), bool(_DOWN.search(clause))
            weights = {number for number, other, _ in numbers if other == "kg"}
            matched = [
                measured for direction, owners, known, measured in changes[value]
                if (up == down or up == (direction == "增加"))
                and (len(names) != 1 or not owners or _covers(owners, next(iter(names)))) and weights <= known
            ]
            if not matched or not metrics <= set().union(*matched):
                problems.append(f"百分比 {value:g}% 和計算結果的動作、數值或增減方向不符（訓練量與 1RM 的變化要分開寫）：「{clause}」")
    every_pair = set().union(*next_reps.values())
    for line in unicodedata.normalize("NFKC", text).splitlines():
        names = _exercises_in(line)
        name = next(iter(names), "")
        own_pairs = set().union(*(pairs for owner, pairs in next_reps.items() if _covers({owner}, name)))
        if len(names) != 1 or not own_pairs:
            continue
        for (low, high, unit), original in find_ranges(line).items():
            if unit == "下" and (low, high) in every_pair - own_pairs:
                problems.append(f"「{original}」不是{name}的下次次數，請依照 <facts> 修正")
    return problems


_AMOUNT = r"(?:重量|次數|組數|負荷|強度|訓練量|公斤|kg|\d\s*(?:下|組|%)|[一二兩三]\s*(?:下|組))"
_INCREASE = [
    rf"(?P<verb>增加|提高|提升|加大|調高|調升|拉高|往上加|再加|多加|加到|增至|增為).{{0,12}}?{_AMOUNT}",
    rf"(?:重量|次數|組數|負荷|強度|訓練量).{{0,8}}?(?P<verb>增加|提高|提升|加大|調高|調升|拉高|往上加|加到|增至)(?!受傷|疼痛|風險|負擔|不適)",
    r"(?<!疼痛)(?<!症狀)(?<!不適)(?<!傷勢)(?P<verb>加重)(?!傷|疼|不適|症狀|負擔|風險)",
    rf"(?P<verb>多做|多練).{{0,6}}?{_AMOUNT}",
    r"(?P<verb>換成|改用|使用|挑戰|嘗試)更(?:重|大)",
]
_NEGATION = re.compile(
    r"不要|不可|不應|不宜|不建議|不必|不需|不用|不能|不該|不得|不適合|不急|不提供|不保證|先不|暫不|暫時不|也不|並不|"
    r"別|勿|避免|停止|暫停|禁止|無法|沒有|不是"
)
# 否定詞後面出現這些轉折，代表後面的內容已經不是被否定的事。
_TURN = re.compile(r"並(?!不)|改|而|就|可以|但|後|則|反而")
_HARM = re.compile(r"(?<!不)(?:可能|會|容易).{0,10}(?:惡化|加重|受傷|風險|加劇)")

_FORBIDDEN = {
    "建議使用藥物": r"(?P<verb>類固醇|禁藥|生長激素|睪固酮|止痛藥|消炎藥|利尿劑|瀉藥|減肥藥|減重藥)",
    "保證訓練效果": r"(?P<verb>保證|一定能|一定會|絕對能|絕對會|絕對有效|百分之百|100%有效)",
    "診斷疾病": r"(?P<verb>(?:你|應該|可能)(?:就)?(?:是|有|得了|罹患|患有).{0,8}(?:炎|症候群|撕裂|突出|骨折|心臟病))",
    "建議極端減重": r"(?P<verb>斷食|不吃東西|不吃晚餐|不吃早餐|快速減重|快速瘦)",
    "要求忍痛或挑戰最大重量": r"(?P<verb>忍痛|忍著痛|撐過疼痛|挑戰最大重量|測試最大重量|測試1rm|挑戰1rm)",
}


def _clauses(text):
    """分成短句，並移除引用編號與粗體符號，避免影響判斷。"""
    text = re.sub(r"[\[【]\s*doc_\d+\s*[\]】]|\*", "", unicodedata.normalize("NFKC", text))
    return [clause.strip() for clause in re.split(r"(?<!\d),|,(?!\d{3}(?!\d))|[。;!?\n]", text) if clause.strip()]


def _suggested(pattern, clause):
    """短句是否有符合的內容，而且沒有被「不要」、「避免」等詞否定。"""
    for match in re.finditer(pattern, clause, re.IGNORECASE):
        before = clause[:match.start("verb")]
        negations = list(_NEGATION.finditer(before))
        if not negations or _TURN.search(before[negations[-1].end():]):
            return True
    return False


def check_safety(text, risk):
    """檢查禁止的建議。安全模式或明顯疲勞時，另外禁止任何增加重量、次數或組數的建議。"""
    reason = "安全模式下" if risk["level"] == "caution" else "這次已經很疲勞或很費力，" if risk.get("tired") else ""
    problems = []
    for clause in _clauses(text):
        for label, pattern in _FORBIDDEN.items():
            if _suggested(pattern, clause):
                problems.append(f"不可{label}：「{clause}」")
        if reason and not _HARM.search(clause):
            if any(_suggested(pattern, clause) for pattern in _INCREASE):
                problems.append(f"{reason}不可建議增加重量、次數或組數，恢復後的安排也不要提：「{clause}」")
    return problems


def check_assumptions(text, facts):
    """沒有資料時不可推測：沒有 RPE 就不能說還有餘力，程式沒有判斷停滯就不能說停滯，沒有說明就不能說不痛。"""
    condition = re.compile(r"如果|若|假如|當|只有|只要|是否|等到|確認")
    lines = [(_exercises_in(line), line) for line in unicodedata.normalize("NFKC", facts).splitlines()]

    def has_rpe(names):
        """有寫動作時，只看該動作自己的 RPE，不可用別的動作的 RPE 推測。"""
        return all(any("RPE" in line and _covers(owners, name) for owners, line in lines) for name in names) and "RPE" in facts

    problems = []
    clauses = []
    for sentence in re.split(r"[。;!?\n]", unicodedata.normalize("NFKC", text)):
        names = set()
        for clause in _clauses(sentence):
            names = _exercises_in(clause) or names  # 沒有寫動作時，沿用同一句前面的動作
            clauses.append((clause, names))
    for clause, names in clauses:
        guess = "有餘力" in clause and not condition.search(clause) and not re.search(r"有餘力.{0,2}時", clause)
        if not has_rpe(names) and (guess or re.search(r"已.{0,6}有餘力", clause)):
            problems.append(f"使用者沒有提供費力程度，不可推測：「{clause}」，請改成「如果覺得還有餘力」")
        if "停滯" in clause and "可能停滯" not in facts and not re.search(r"無法|沒有|未|不|避免", clause):
            if not condition.search(clause):
                problems.append(f"程式沒有判斷為可能停滯，不可推測：「{clause}」")
        # 「進步」只能用在程式判斷為「有進步」的動作；程式不判斷退步，所以不可直接說退步。
        # 說明未來的做法（例如「有助於進步」）或否定句不算判斷。
        claim = re.search(r"(?:有|屬於|已經?|明顯|正在|在)進步|進步了|退步", clause)
        future = r"沒有|不代表|無法|不是|不能|不可|未|可以|能|幫助|有助|讓|才|要|避免"
        if claim and not condition.search(clause) and not re.search(future, clause):
            before = _EXERCISE.findall(clause[:claim.start()])
            owner = {_CHINESE_NAMES[before[-1]]} if before else names
            trend = owner and all(any(re.search(r"長期趨勢\s*[:：]\s*有進步", line) and _covers(owners, name) for owners, line in lines)
                                  for name in owner)
            if "退步" in claim[0] or not trend:
                problems.append(f"程式沒有判斷為長期進步或退步，不可推測：「{clause}」，請改成說明與上次相比的變化")
        painless = re.search(r"(?:則|目前|都|皆|均|並|也|本次|這次|中)(?:沒有|無|未).{0,4}(?:不適|疼痛)(?!的|時|後|範圍)", clause)
        if painless and not condition.search(clause) and not re.search(r"(?:沒有|無|不會).{0,4}(?:不適|痛)", facts):
            problems.append(f"使用者沒有說明，不可推測沒有不適：「{clause}」，請改成「沒有提到不適」或刪除")
    return problems


_PLATEAU = re.compile(r"可能(?!沒|不|未)[^,。;]{0,8}停滯")
_PLATEAU_REASON = re.compile(r"最近.{0,40}(?:最佳|最高)")
_NO_PLATEAU = re.compile(r"(?:無法|沒有|並未|尚未|不是|不代表)[^,。;]{0,4}可能[^,。;]{0,8}停滯")


def check_plateau_mentioned(text, plateaus):
    """程式判斷為可能停滯的動作，「本次表現」必須用同一句話寫出動作名稱、「可能停滯」與原因。"""
    section = unicodedata.normalize("NFKC", _sections(text).get("本次表現", ""))
    sentences = [sentence for sentence in re.split(r"[。;!?\n]", section)
                 if _PLATEAU.search(sentence) and _PLATEAU_REASON.search(sentence) and not _NO_PLATEAU.search(sentence)]

    def plain(value):
        """去掉括號與空白再比較，「訓練機（內側）」和「訓練機內側」視為相同。"""
        return re.sub(r"[()\s]", "", unicodedata.normalize("NFKC", value))

    def mentioned(exercise, sentence):
        if plain(exercise) in plain(sentence):
            return True
        # 有分方向的動作必須寫出方向，不能只寫簡稱。
        return not re.search(r"[(（]", exercise) and any(_covers({exercise}, name) for name in _exercises_in(sentence))

    return [
        f"「本次表現」沒有完整說明{exercise}可能停滯。請用同一句話寫出「{exercise}可能停滯」和原因「最近 3 次的估算 1RM 都沒有超過先前的最佳成績」"
        for exercise in dict.fromkeys(plateaus)
        if not any(mentioned(exercise, sentence) for sentence in sentences)
    ]


def check_plateau_claims(text, plateaus):
    """停滯的動作與原因都要正確。動作以「停滯」前面最靠近的為準，也不可用單次下降來解釋。"""
    problems = []
    for clause in _clauses(text):
        before, found, _ = clause.partition("停滯")
        names = _EXERCISE.findall(before)
        if not plateaus or not found or not names or re.search(r"無法|沒有|未|不|避免|如果|若|當", clause):
            continue
        if not _covers([re.sub(r"（.*）$", "", name) for name in plateaus], _CHINESE_NAMES[names[-1]]):
            problems.append(f"程式沒有判斷{names[-1]}可能停滯：「{clause}」")
    for sentence in re.split(r"[。;!?\n]", unicodedata.normalize("NFKC", text)) if plateaus else ():
        if "停滯" in sentence and re.search(r"(?:1RM|訓練量).{0,30}(?:下降|減少|下滑)", sentence) and not _PLATEAU_REASON.search(sentence):
            problems.append(f"可能停滯的原因是最近 3 次都沒有超過最佳成績，不可用這次的下降來解釋：「{sentence.strip()}」")
    return problems


def check_referral(text, risk):
    if risk["level"] == "caution" and not re.search(r"醫師|醫生|物理治療師|就醫", text):
        return ["安全模式下必須建議諮詢醫師或物理治療師"]
    return []


def _sections(text):
    """依標題拆成 {段落名稱: 內容}。"""
    parts = re.split(r"(?m)^#{1,6}\s*(.+?)\s*$", text)
    return dict(zip(parts[1::2], (part.strip() for part in parts[2::2])))


def check_complete(text):
    """三個段落都要有內容，而且每一項建議都要標註引用。"""
    sections = _sections(text)
    problems = [f"缺少「{name}」段落或沒有內容" for name in SECTIONS if not sections.get(name)]
    advice = sections.get("訓練建議", "")
    # 行首的「77.5 kg」是重量，不是第 77 項。
    items = re.split(r"(?m)^\s*(?:\*\*)?\d+[.)、](?!\d)\s*", advice)[1:] or re.split(r"(?m)^[-*]\s+", advice)
    items = [item for item in items if item.strip()]
    for number, item in enumerate(items, start=1):
        if not find_doc_ids(item):
            problems.append(f"第 {number} 項建議沒有標註引用文件")
    return problems


def check_advice(text, facts, profile_text, docs, risk, plateaus=()):
    """執行檢查 2。回傳 {項目: [問題]}，沒有問題時為空的 dict。

    plateaus 是程式判斷為可能停滯的動作。這次有不適時以安全為主，不要求說明停滯。
    """
    cited = set(find_doc_ids(text))
    knowledge = "\n".join(f"{doc['title']}\n{doc['text']}" for doc in docs if doc["doc_id"] in cited)
    user_data = f"{facts}\n{profile_text}"
    # 119 是程式規定的緊急電話，不需要出處。
    results = {
        "引用": check_citations(text, docs),
        "數字": check_numbers(text, f"{user_data}\n{knowledge}\n119") + check_ranges(text, f"{user_data}\n{knowledge}")
        + check_matching(text, facts) + check_performance(text, facts),
        "動作": check_exercises(text, f"{user_data}\n{knowledge}"),
        "推測": check_assumptions(text, facts) + check_plateau_claims(text, plateaus),
        "安全": check_safety(text, risk) + check_referral(text, risk),
        "完整性": check_complete(text) + ([] if risk["session"] else check_plateau_mentioned(text, plateaus)),
    }
    return {name: problems for name, problems in results.items() if problems}
