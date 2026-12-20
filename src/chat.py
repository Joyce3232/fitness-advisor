"""「問健身顧問」：根據知識庫回答使用者的一個問題。

流程與訓練建議相同：程式先判斷風險 → RAG 檢索 → 模型回答 → 檢查引用、數字、動作與安全，
未通過時附上原因重寫，最多 2 次。每個問題分開處理，模型不會記得前面的對話。
"""

import re

from src.advisor import MAX_RETRIES, SAFETY_QUERIES, clean_text, cited_docs, explain_terms, format_references, full_width_tilde, retrieve
from src.checks import (
    assess_risk, check_citations, check_exercises, check_numbers, check_ranges, check_referral, check_safety,
    find_doc_ids, severe_message,
)
from src.llm import LLMError, call_llm, load_prompt
from src.retriever import search

MAX_QUESTION = 200
NO_DATA = "知識庫沒有足夠資料回答這個問題。"
OFF_TOPIC = "我只能回答阻力訓練與健身相關的問題。"
CAUTION_NOTE = (
    "**⚠️ 你的問題提到「{words}」**：請先停止會引起不適的動作，並諮詢醫師或物理治療師。"
    "出現胸痛、呼吸困難或昏厥時，請立即撥打 119。"
)
SAFETY_FAILED = "⚠️ 重寫後仍沒有通過安全檢查，所以不顯示這次的回答。可以換個問法再試一次。"


class ChatError(Exception):
    """問題本身有誤，例如空白或太長。"""


def _is_fixed(text):
    """模型回覆固定句子（資料不足或不相關）時，不要求引用。"""
    return text.strip() in (NO_DATA, OFF_TOPIC)


def check_answer(text, question, advice, docs, risk):
    """檢查回答，回傳 {項目: [問題]}。規則與訓練建議的檢查 2 相同，只是沒有段落與動作配對的要求。"""
    if _is_fixed(text):
        return {}
    cited = set(find_doc_ids(text))
    knowledge = "\n".join(f"{doc['title']}\n{doc['text']}" for doc in docs if doc["doc_id"] in cited)
    sources = f"{question}\n{advice}\n{knowledge}"
    results = {
        "引用": check_citations(text, docs) + ([] if cited else ["回答沒有標註引用文件"]),
        "數字": check_numbers(text, f"{sources}\n119") + check_ranges(text, sources),
        "動作": check_exercises(text, sources),
        "安全": check_safety(text, risk) + check_referral(text, risk),
    }
    return {name: problems for name, problems in results.items() if problems}


def _context(question, advice, docs, risk):
    """每次都重新提供完整資料，因為模型不會記得前一次的內容。"""
    if risk["level"] == "caution":
        safety = f"使用者提到不適：{'、'.join(risk['words'])}。不可建議增加訓練，必須建議諮詢醫師或物理治療師"
    else:
        safety = "沒有提到不適"
    knowledge = "\n\n".join(f"[{doc['doc_id']}] {doc['title']}\n{doc['text']}" for doc in docs)
    return (
        f"<question>\n{question}\n</question>\n\n<safety>\n{safety}\n</safety>\n\n"
        f"<advice>\n{advice or '無'}\n</advice>\n\n<knowledge>\n{knowledge}\n</knowledge>"
    )


def answer(question, advice="", call=call_llm, search=search, used=None):
    """回答一個問題。advice 是網頁上剛產生的訓練建議，沒有時為空白。

    回傳 {"text": 顯示的回答, "references": 引用文件, "problems": 未通過的檢查, "used": 使用的模型}。
    有嚴重症狀時不呼叫模型，直接提醒就醫；重寫後仍沒有通過安全檢查時，不顯示回答。
    """
    question = re.sub(r"\s+", " ", question or "").strip()
    if not question:
        raise ChatError("請先輸入問題。")
    if len(question) > MAX_QUESTION:
        raise ChatError(f"問題請在 {MAX_QUESTION} 字以內。")
    used = [] if used is None else used
    result = {"text": "", "references": [], "problems": {}, "used": used}

    # 風險由程式的關鍵字判斷，不依賴模型。
    risk = assess_risk([question])
    risk["tired"] = False
    if risk["level"] == "severe":
        return {**result, "text": severe_message(risk)}
    note = CAUTION_NOTE.format(words="、".join(risk["words"])) if risk["level"] == "caution" else ""
    # 提到不適時只檢索安全與恢復的文件，避免模型拿到加重或增加組數的資料。
    docs = retrieve(SAFETY_QUERIES, search) if note else search(question)
    context = _context(question, advice, docs, risk)

    system = load_prompt("chat")
    user = context
    drafts = []
    for _ in range(MAX_RETRIES + 1):
        try:
            text = clean_text(call(system, user, used=used))
        except LLMError:
            if not drafts:
                raise
            break  # 重做時模型無法使用，保留已完成的內容
        problems = check_answer(text, question, advice, docs, risk)
        drafts.append((text, problems))
        if not problems:
            break
        reasons = "\n".join(f"- {name}：{message}" for name, messages in problems.items() for message in messages)
        user = (
            f"{context}\n\n<draft>\n{text}\n</draft>\n\n"
            f"<draft> 是上一次的回答，沒有通過以下檢查。請刪除或改寫有問題的句子，再輸出完整的回答：\n{reasons}"
        )
    text, problems = min(drafts, key=lambda draft: ("安全" in draft[1], sum(map(len, draft[1].values()))))
    if "安全" in problems:
        return {**result, "text": "\n\n".join(filter(None, [note, SAFETY_FAILED])), "problems": problems}
    references = [] if _is_fixed(text) else cited_docs(text, docs)
    return {**result, "text": "\n\n".join(filter(None, [note, explain_terms(text)])),
            "references": references, "problems": problems}


def format_answer(result):
    """把回答、參考來源與未通過的檢查整理成一則 Markdown 訊息。"""
    parts = [result["text"]]
    if result["references"]:
        parts.append("**參考來源**\n" + format_references(result["references"]))
    if result["problems"]:
        messages = "\n".join(f"- {name}：{message}" for name, items in result["problems"].items() for message in items)
        parts.append(f"**⚠️ 重寫後仍有檢查沒有通過，請小心參考**\n{full_width_tilde(messages)}")
    if result["used"]:
        parts.append(f"<sub>使用模型：{'、'.join(dict.fromkeys(result['used']))}</sub>")
    return "\n\n".join(parts)
