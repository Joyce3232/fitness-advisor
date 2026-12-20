"""建議模組：整理分析結果 → 產生檢索問題 → 規劃重點 → 撰寫建議。

數值全部來自 calculator.py，模型只負責挑選重點與寫成文字。
風險判斷與建議內容的檢查在 checks.py。
"""

import json
import re

from src.analysis import compare_with_history
from src.calculator import (
    calculate_entry, format_kg, next_reps, next_weight, percent_of_1rm, ready_to_add_weight, summarize, total_by_date,
)
from src.checks import (
    assess_risk, caution_message, check_advice, check_assumptions, check_exercises, check_matching, check_numbers,
    check_ranges, check_safety, find_doc_ids, severe_message,
)
from src.llm import LLMError, LLMFormatError, call_llm, load_prompt
from src.parser import FIELD_NAMES
from src.retriever import search

GOALS = ["增肌", "肌力", "減脂", "維持健康"]
EXPERIENCES = ["新手", "中階", "進階"]
EQUIPMENT = ["槓鈴", "啞鈴", "器械", "彈力帶", "只有徒手"]
PROFILE_NAMES = {
    "goal": "訓練目標",
    "experience": "訓練經驗",
    "days_per_week": "每週可訓練天數",
    "equipment": "可使用的器材",
    "injuries": "傷病或需要避免的動作（沒有請填「無」）",
}
TARGET_LABEL = "每組目標次數"  # 可以不填，不列入 PROFILE_NAMES 的必填檢查

MAX_DOCS = 6
MAX_POINTS = 3
MAX_RETRIES = 2

GOAL_QUERIES = {
    "增肌": ["增肌時每個肌群每週要練幾組？", "增肌目標的重量與次數範圍", "增肌目標的組間休息要多久？"],
    "肌力": ["提升最大肌力的重量、組數與每週次數", "肌力目標的組間休息要多久？"],
    "減脂": ["一般成年人每週的肌力與有氧活動建議"],
    "維持健康": ["一般成年人每週的肌力與有氧活動建議"],
}
# 有疼痛或不適時，只用這兩個問題檢索安全與恢復的文件。
SAFETY_QUERIES = ("肌肉痠痛與受傷疼痛的差別，什麼時候要停止訓練或就醫？", "停練或受傷後如何逐步恢復訓練？")
TIRED_WORDS = ("累", "疲", "沒力", "無力", "睡")
HIGH_RPE = 9

# 模型常用特殊的連字號與空格，統一後才能正確核對數字。
_CHARACTERS = str.maketrans({"\u2010": "-", "\u2011": "-", "\u00a0": " ", "\u202f": " ", "\u2009": " "})
TERMS = {
    "1RM": "估計只能舉起 1 下的最大重量",
    "訓練量": "重量 × 次數 × 組數的總和",
    "RPE": "自己感覺的費力程度，10 為盡全力",
    "RIR": "做完一組後，估計還能再做幾下",
    "減量週": "暫時減少訓練，讓身體恢復",
    "漸進超負荷": "一點一點增加重量或次數",
}
GOAL_NOTES = {"減脂": "知識庫沒有飲食與熱量的資料，以下只提供肌力訓練與活動量的建議。"}


class AdvisorError(Exception):
    """無法產生建議。訊息可以直接顯示給使用者。"""


def missing_profile(profile):
    """回傳還沒填寫的個人設定名稱，不自行假設。"""
    return [label for name, label in PROFILE_NAMES.items() if not profile.get(name)]


def build_facts(entries, allow_increase=True, comparison=(), target_reps=None):
    """將訓練紀錄與計算結果整理成文字，供模型引用。數值只取自 calculator.py。

    安全模式或明顯疲勞時 allow_increase 為 False，不提供下次可以增加的次數或重量。
    comparison 是 analysis.py 整理的歷史比較；target_reps 是使用者設定的每組目標次數。
    """
    lines = []
    groups = summarize(entries)
    best_1rm = {(group["date"], group["exercise"]): group["best_1rm"] for group in groups}
    for entry in entries:
        result = calculate_entry(entry)
        parts = [f"{entry['date']} {entry['exercise']}"]
        if entry["weight"] is not None:
            label = {"per_hand": "單手", "per_side": "單邊"}.get(entry["load_type"], "")
            parts.append(f"{label}重量 {entry['weight']:g} {entry['unit'] or '（單位未提供）'}")
        if entry["bar_weight_kg"] is not None:
            parts.append(f"槓重 {entry['bar_weight_kg']:g} kg")
        if entry["sets"] is not None:
            parts.append(f"{entry['sets']} 組")
        if entry["reps"] is not None:
            parts.append(f"每組 {entry['reps']} 下")
        if entry["rpe"] is not None:
            parts.append(f"RPE {entry['rpe']:g}")
        if entry["note"]:
            parts.append(f"備註：{entry['note']}")
        if result["note"]:
            parts.append(result["note"])
        if result["missing"]:
            parts.append("缺少" + "、".join(FIELD_NAMES[name] for name in result["missing"]) + "，所以有些結果無法計算")
        best = best_1rm[entry["date"], entry["exercise"]].get(result["e1rm_basis"])
        percent = percent_of_1rm(result["base_kg"], best)
        if percent is not None:
            parts.append(f"這個重量約為估算 1RM 的 {percent:.0f}%")
        if allow_increase and entry["reps"] is not None:
            parts.append(_next_step(entry, target_reps))
        lines.append("- " + "，".join(parts))

    for group in groups:
        best = "、".join(f"{format_kg(value)} kg（{basis}）" for basis, value in group["best_1rm"].items())
        lines.append(
            f"- {group['date']} {group['exercise']} 總計：訓練量 {_kg(group['volume_kg'])}，估算 1RM {best or '無法估算'}"
        )
    for total in total_by_date(groups):
        lines.append(f"- {total['date']} 所有動作合計訓練量：{_kg(total['volume_kg'])}"
                     f"（{total['count']} 個動作中有 {total['included']} 個可計算）")
    lines += [f"- {line}" for line in comparison]
    return "\n".join(lines)


def _next_step(entry, target_reps):
    """下次的建議：比目標次數多做 1 下以上時加重 2～10%，否則重量不變、多做 1～2 下。"""
    reps = entry["reps"]
    if ready_to_add_weight(reps, target_reps):
        weights = next_weight(entry)
        if weights is None:
            return f"已比目標次數 {target_reps} 下多做 {reps - target_reps} 下，但缺少重量資料，無法計算下次的重量"
        label = {"per_hand": "單手", "per_side": "單邊"}.get(entry["load_type"], "")
        return (f"已比目標次數 {target_reps} 下多做 {reps - target_reps} 下，下次可以把重量增加 2～10%，"
                f"{label}約 {format_kg(weights[0])}～{format_kg(weights[1])} {entry['unit']}，每組回到 {target_reps} 下")
    low, high = next_reps(reps)
    return f"只有覺得還有餘力時，下次才在重量不變下試每組 {low}～{high} 下"


def _kg(value):
    return "無法計算" if value is None else f"{format_kg(value)} kg"


NEXT_TITLE = "## 下次訓練怎麼做"
NEXT_INTRO = ("以下由程式依固定規則整理：重量與組數不變，只在覺得還有餘力時，每組比這次多做 1～2 下"
              "（本專案自訂的保守規則，不是運動科學標準）。動作變形或感到疼痛時就停止。")
NEXT_TARGET = ("有填每組目標次數時，比目標多做 1 下以上的動作，依美國運動醫學會的建議（知識庫 doc_001）把重量增加 2～10%，"
               "每組回到目標次數；器材沒有這個範圍內的重量時，維持原本的重量。")
NEXT_SAFETY = "這次啟動了安全模式，程式不安排下次的重量、次數與組數。請先諮詢醫師或物理治療師，再依專業人員的意見恢復訓練。"


def _load_text(entry):
    """顯示原始重量與計算方式，例如「單手 12 kg」。"""
    if entry["weight"] is None:
        return "徒手" if entry["load_type"] == "bodyweight" else "重量未記錄"
    label = {"per_hand": "單手 ", "per_side": "單邊 ", "bodyweight": "額外負重 "}.get(entry["load_type"], "")
    bar = f"（槓重 {entry['bar_weight_kg']:g} kg）" if entry["bar_weight_kg"] is not None else ""
    return f"{label}{entry['weight']:g} {entry['unit'] or '（單位未提供）'}{bar}"


def next_session(entries, allow_increase=True, safety=False, target_reps=None):
    """依這次的紀錄列出下次的重量、組數與次數，每個動作只看範圍內最後一次訓練。

    重量與組數照舊；allow_increase 時次數使用 calculator.next_reps，否則維持這次的次數。
    安全模式時不安排任何數字。回傳 Markdown 段落，數字都來自紀錄或程式計算。
    """
    if safety:
        return f"{NEXT_TITLE}\n{NEXT_SAFETY}"
    latest = {}
    for entry in entries:
        latest[entry["exercise"]] = max(latest.get(entry["exercise"], ""), entry["date"] or "")
    rows = {}  # 同一天重量與次數相同的紀錄合併，組數相加
    for entry in entries:
        if (entry["date"] or "") != latest[entry["exercise"]]:
            continue
        key = (entry["exercise"], _load_text(entry), entry["reps"])
        sets = rows.get(key, (0, entry))[0]
        rows[key] = (None if sets is None or entry["sets"] is None else sets + entry["sets"], entry)
    lines = [NEXT_TITLE, NEXT_INTRO if allow_increase else
             "這次的備註提到疲勞，或 RPE 達到 9 以上，所以下次先維持相同的重量、組數與次數，不增加訓練。"]
    if allow_increase and target_reps is not None:
        lines[1] += NEXT_TARGET
    for (name, load, reps), (sets, entry) in rows.items():
        parts = [load, f"{sets} 組" if sets is not None else "組數未記錄"]
        weights = next_weight(entry) if allow_increase and ready_to_add_weight(reps, target_reps) else None
        if reps is None:
            parts.append("次數未記錄，下次請記下每組做幾下")
        elif allow_increase and ready_to_add_weight(reps, target_reps):
            label = {"per_hand": "單手", "per_side": "單邊"}.get(entry["load_type"], "")
            parts.append(f"這次每組 {reps} 下，已超過目標 {target_reps} 下；下次重量改為{label}約 "
                         f"{format_kg(weights[0])}～{format_kg(weights[1])} {entry['unit']}，每組 {target_reps} 下" if weights else
                         f"這次每組 {reps} 下，已超過目標 {target_reps} 下，但缺少重量資料，無法計算下次的重量")
        elif allow_increase:
            low, high = next_reps(reps)
            parts.append(f"每組 {low}～{high} 下；做不到就維持 {reps} 下")
        else:
            parts.append(f"每組 {reps} 下")
        lines.append(f"- **{name}**：" + "，".join(parts))
    return "\n".join(lines)


def add_next_session(text, section):
    """把「下次訓練怎麼做」放在「安全提醒」之前，讓安全提醒維持在最後。"""
    head, mark, tail = text.partition("## 安全提醒")
    return f"{head.rstrip()}\n\n{section}\n\n{mark}{tail}" if mark else f"{text.rstrip()}\n\n{section}"


def is_tired(entries):
    """備註提到疲勞，或 RPE 達到 HIGH_RPE 時，不適合再增加訓練。"""
    return any(
        (entry["rpe"] or 0) >= HIGH_RPE or any(word in entry["note"] for word in TIRED_WORDS) for entry in entries
    )


def build_queries(profile, entries, risk, plateaus=()):
    """依分析結果、個人設定與風險產生檢索問題，越前面越重要。不直接使用原始紀錄。"""
    if risk["session"]:
        # 這次訓練有不適時，只查安全與恢復的內容，避免模型拿到加重或增加組數的資料。
        return list(SAFETY_QUERIES)
    queries = [SAFETY_QUERIES[0]] if risk["level"] == "caution" else []
    if is_tired(entries):
        queries.append("疲勞累積時何時安排減量週（deload）？")
    elif risk["level"] == "none":
        if plateaus:
            queries.append("進步停滯、暫時無法加重時可以怎麼做？")
        queries.append("什麼時候可以增加重量或次數？")
    if profile["experience"] == "新手":
        queries.append("新手與有經驗者的訓練量差異")
    queries += GOAL_QUERIES[profile["goal"]]
    queries.append(f"每週訓練 {profile['days_per_week']} 天，該怎麼分配訓練頻率？")
    return queries


def retrieve(queries, search=search):
    """合併各問題的檢索結果：先取每題的第 1 名，再取第 2、3 名，最多 MAX_DOCS 篇。

    問題只有 1～2 個時（例如有疼痛），只取每題的第 1 名，避免混入無關的文件。
    """
    results = [search(query) for query in queries]
    if len(queries) <= 2:
        results = [result[:1] for result in results]
    docs = {}
    for rank in range(max(map(len, results), default=0)):
        for result in results:
            if rank < len(result) and len(docs) < MAX_DOCS:
                docs.setdefault(result[rank]["doc_id"], result[rank])
    return list(docs.values())


def _profile_text(profile):
    equipment = "、".join(profile["equipment"])
    return (
        f"訓練目標：{profile['goal']}\n訓練經驗：{profile['experience']}\n"
        f"每週可訓練天數：{profile['days_per_week']} 天\n可使用的器材：{equipment}\n"
        f"傷病或需要避免的動作：{profile['injuries']}\n"
        f"{TARGET_LABEL}：{_target_text(profile.get('target_reps'))}"
    )


def _target_text(target_reps):
    return f"{target_reps} 下" if target_reps else "未填寫"


def _context(profile_text, facts, docs, risk):
    """每次呼叫都重新提供完整資料，因為模型不會記得前一次的內容。"""
    if risk["level"] == "caution":
        safety = f"安全模式：啟動。原因：{'、'.join(risk['words'])}"
    else:
        safety = "安全模式：未啟動"
        if risk["tired"]:
            safety += "。這次已經很疲勞或很費力，不可建議增加重量、次數或組數，優先考慮恢復"
    knowledge = "\n\n".join(f"[{doc['doc_id']}] {doc['title']}\n{doc['text']}" for doc in docs)
    return (
        f"<profile>\n{profile_text}\n</profile>\n\n<safety>\n{safety}\n</safety>\n\n"
        f"<facts>\n{facts}\n</facts>\n\n<knowledge>\n{knowledge}\n</knowledge>"
    )


def make_plan(context, doc_ids, call=call_llm, used=None, check=lambda points: []):
    """第一次呼叫：挑出最多 3 個建議重點。格式或內容不符時最多重做 2 次。

    check 檢查重點的內容。格式正確但內容仍不符時，交給撰寫後的檢查 2 把關。
    """
    system = load_prompt("plan")
    problem = ""
    usable = None
    for _ in range(MAX_RETRIES + 1):
        user = context + (f"\n\n上一次的輸出有問題：{problem}。請重新輸出完整的 JSON。" if problem else "")
        try:
            points, problem = _check_plan(call(system, user, json_mode=True, used=used), doc_ids)
        except LLMFormatError:
            problem = "不是正確的 JSON"
        if not problem:
            usable = points
            problem = "；".join(check(points))
            if not problem:
                return points
    if usable:
        return usable
    raise AdvisorError(f"規劃建議時沒有通過檢查（{problem}），請再試一次。")


def _check_plan(reply, doc_ids):
    try:
        points = json.loads(reply)["points"]
        points = [
            {"topic": point["topic"].strip(), "advice": point["advice"].strip(), "basis": list(point["basis"])}
            for point in points
        ]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None, "格式不符合規定"
    if not 1 <= len(points) <= MAX_POINTS:
        return None, f"重點必須是 1～{MAX_POINTS} 個"
    for point in points:
        if not point["topic"] or not point["advice"]:
            return None, "topic 或 advice 是空白"
        if not point["basis"] or any(doc_id not in doc_ids for doc_id in point["basis"]):
            return None, "basis 必須使用 knowledge 中的文件編號"
    return points, ""


def full_width_tilde(text):
    """把半形的 ~ 換成全形。Markdown 會把兩個 ~ 之間當成刪除線，讓「8~9 下」顯示成「89 下」。"""
    return text.replace("~", "～")


def clean_text(text):
    """統一特殊字元與引用格式，並移除數字中當作千分位的空格，例如「3 920」。"""
    text = re.sub(r"(?<=\d)[\u00a0\u202f\u2009](?=\d{3}(?!\d))", "", text)
    # 將 [doc_001, doc_002] 拆成 [doc_001][doc_002]。
    text = re.sub(
        r"[\[【]\s*(doc_\d+(?:\s*[,，、;；]\s*doc_\d+)*)\s*[\]】]",
        lambda match: "".join(f"[{doc_id}]" for doc_id in re.findall(r"doc_\d+", match[1])), text,
    )
    return full_width_tilde(text.translate(_CHARACTERS)).strip()


def explain_terms(text):
    """專有名詞第一次出現時，由程式加上解釋；模型已經用括號說明的就不重複。"""
    for term, meaning in TERMS.items():
        match = re.search(re.escape(term) + r"(?!\s*[（(])", text)
        if match and match.start() == text.find(term):
            text = f"{text[:match.end()]}（{meaning}）{text[match.end():]}"
    return text


def write_advice(context, points, check, call=call_llm, used=None, report=lambda message: None):
    """第二次呼叫：依重點寫成完整建議，並執行檢查 2。未通過時附上原因，最多重做 2 次。

    回傳 (建議, 未通過的項目)。仍未通過時，保留沒有安全問題而且問題最少的一份。
    """
    system = load_prompt("write")
    plan = json.dumps(points, ensure_ascii=False, indent=2)
    request = f"{context}\n\n<plan>\n{plan}\n</plan>"
    user = request
    drafts = []
    for attempt in range(MAX_RETRIES + 1):
        report(f"檢查沒有通過，正在重寫（第 {attempt} 次）…" if attempt else "正在撰寫並檢查建議…")
        try:
            text = clean_text(call(system, user, used=used))
        except LLMError:
            if not drafts:
                raise
            break  # 重做時模型無法使用，保留已完成的內容
        problems = check(text)
        drafts.append((text, problems))
        if not problems:
            break
        reasons = "\n".join(f"- {name}：{message}" for name, messages in problems.items() for message in messages)
        user = (
            f"{request}\n\n<draft>\n{text}\n</draft>\n\n"
            f"<draft> 是上一次的輸出，沒有通過以下檢查。請刪除或改寫有問題的句子，再輸出完整的三個段落：\n{reasons}"
        )
    return min(drafts, key=lambda draft: ("安全" in draft[1], sum(map(len, draft[1].values()))))


def cited_docs(text, docs):
    """回傳內文有引用而且存在的文件。"""
    by_id = {doc["doc_id"]: doc for doc in docs}
    return [by_id[doc_id] for doc_id in find_doc_ids(text) if doc_id in by_id]


def format_references(docs):
    """列出引用文件與所有原始來源的連結。"""
    lines = []
    for doc in docs:
        links = [f"[{doc['source_title']}]({doc['source_url']})"]
        number = 2
        while f"source{number}_url" in doc:
            links.append(f"[{doc[f'source{number}_title']}]({doc[f'source{number}_url']})")
            number += 1
        lines.append(f"- **[{doc['doc_id']}] {doc['title']}**：" + "；".join(links))
    return "\n".join(lines)


def advise(profile, entries, call=call_llm, search=search, progress=None, raw_text="", soreness_confirmed=False,
           history=(), summary_lines=()):
    """執行完整流程。progress 可傳入函式，用來顯示目前進行到哪一步。

    raw_text 是使用者原本輸入的文字，只用來判斷風險，避免解析時漏掉疼痛的描述。
    history 是已儲存的紀錄，用來和這次比較；summary_lines 是一週報告的合計。
    有嚴重症狀時不呼叫模型，blocked 為就醫提醒；安全檢查未通過時 text 為空白。
    """
    risk = assess_risk([raw_text, *(entry["note"] for entry in entries)], profile.get("injuries"), soreness_confirmed)
    risk["tired"] = is_tired(entries)
    result = {"blocked": "", "notice": caution_message(risk), "text": "", "problems": {}, "goal_note": "",
              "points": [], "docs": [], "references": [], "used": [], "comparison": [], "risk": risk}
    if risk["level"] == "severe":
        return {**result, "blocked": severe_message(risk)}
    missing = missing_profile(profile)
    if missing:
        raise AdvisorError("請先填寫：" + "、".join(missing))

    report = progress or (lambda message: None)
    used = result["used"]
    comparison, plateaus = compare_with_history(entries, list(history))
    comparison = [*summary_lines, *comparison]
    allow_increase = risk["level"] == "none" and not risk["tired"]
    target_reps = profile.get("target_reps")
    facts = build_facts(entries, allow_increase, comparison, target_reps)
    profile_text = _profile_text(profile)
    report("正在查詢知識庫（第一次需要約 30 秒載入模型）…")
    docs = retrieve(build_queries(profile, entries, risk, plateaus), search)
    context = _context(profile_text, facts, docs, risk)

    def check_plan_content(points):
        text = "\n".join(f"{point['topic']}。{point['advice']}" for point in points)
        basis = {doc_id for point in points for doc_id in point["basis"]}
        sources = "\n".join([facts, profile_text, *(f"{doc['title']}\n{doc['text']}" for doc in docs if doc["doc_id"] in basis)])
        return (check_numbers(text, sources) + check_ranges(text, sources) + check_matching(text, facts)
                + check_exercises(text, sources)
                + check_assumptions(text, facts) + check_safety(text, risk))

    report("正在規劃建議重點…")
    points = make_plan(context, {doc["doc_id"] for doc in docs}, call, used, check_plan_content)
    text, problems = write_advice(
        context, points, lambda draft: check_advice(draft, facts, profile_text, docs, risk, plateaus), call, used, report)
    references = cited_docs(text, docs)
    if "安全" in problems:
        text, references = "", []  # 安全優先：沒有通過安全檢查的建議不顯示
    if text:  # 檢查 2 只檢查模型寫的文字；這一段由程式產生，通過檢查後才加入
        text = add_next_session(explain_terms(text), next_session(entries, allow_increase, risk["level"] == "caution", target_reps))
    return {**result, "text": text,"problems": problems, "comparison": comparison, "points": points, "docs": docs,
            "references": references, "goal_note": GOAL_NOTES.get(profile["goal"], "")}


def describe_checks(result):
    """說明檢查 2 的結果，供畫面與報告使用。"""
    if not result["text"]:
        return "⚠️ 重寫後仍沒有通過**安全檢查**，所以不顯示這次的建議。計算結果不受影響，可以再試一次。"
    if result["problems"]:
        messages = [f"- {name}：{message}" for name, items in result["problems"].items() for message in items]
        # 檢查時會把全形符號轉成半形，顯示前要換回來。
        return "**⚠️ 重寫後仍有以下項目沒有通過檢查，請不要直接採用相關內容**\n\n" + full_width_tilde("\n".join(messages))
    return "✅ 已通過引用、數字、動作、推測、安全與完整性檢查。這是程式的規則檢查，仍可能有遺漏。"
