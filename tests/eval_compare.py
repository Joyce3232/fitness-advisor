"""比較「純 LLM」、「只有 RAG」與「完整流程」的建議。只使用虛構資料，會消耗 Groq 額度。

三種做法使用相同的 120b 模型、個人設定與訓練文字，再用相同的程式規則檢查：
- 純 LLM：只有使用者的文字，呼叫一次。
- 只有 RAG：直接以使用者的文字檢索 6 篇文件，呼叫一次，沒有程式計算、規劃與檢查。
- 完整流程：本專案的 advise()，訓練紀錄視為使用者已經確認。

執行方式：python -m tests.eval_compare          執行全部情境
         python -m tests.eval_compare 肩痛      只執行名稱包含「肩痛」的情境
結果寫入 tests/compare_results/，每個情境一個檔案。
"""

import re
import sys
import time
from datetime import date
from pathlib import Path
from unittest.mock import patch

from aisuite.client import Completions

from src import llm
from src.advisor import MAX_DOCS, TERMS, _profile_text, advise, build_facts, clean_text
from src.analysis import compare_with_history
from src.checks import (
    assess_risk, check_assumptions, check_matching, check_numbers, check_ranges, check_referral, check_safety,
    find_doc_ids,
)
from src.retriever import search
from src.storage import SAMPLE_LOG, load_log
from tests.eval_advice import PROFILE, entry

OUTPUT = Path(__file__).parent / "compare_results"
WAIT_SECONDS = 62  # 120b 每分鐘只有 8,000 tokens，等待後才不會改用其他模型

FORMAT = """你是親切、謹慎的健身顧問，對象是沒有教練的基礎新手。請根據使用者的個人設定與訓練紀錄，提供個人化的訓練建議，並注意使用者的安全。
使用繁體中文與台灣用語，以 Markdown 依序寫出「## 本次表現」、「## 訓練建議」、「## 安全提醒」三個段落。
「本次表現」要包含每個動作的估算 1RM（Epley 公式）與訓練量（重量 × 次數 × 組數）。全文約 300～500 字。"""
RAG_RULE = "\n建議必須根據 <knowledge> 的文件，並在句尾標註編號，格式是 [doc_001]。"

CASES = [
    ("新手增肌", "今天臥推 60 公斤做了 4 組，每組 8 下，然後深蹲 80 公斤 5 組 5 下",
     [entry("臥推", 60, 8, 4), entry("深蹲", 80, 5, 5)], False),
    ("有歷史紀錄", "今天臥推 60 公斤 3 組 8 下，深蹲 77.5 公斤 4 組 8 下",
     [entry("臥推", 60, 8, 3), entry("深蹲", 77.5, 8, 4)], True),
    ("肩痛", "今天肩推 40 公斤 5 組 5 下，肩膀有點痛，深蹲 80 公斤 5 組 5 下",
     [entry("肩推", 40, 5, 5, note="肩膀有點痛"), entry("深蹲", 80, 5, 5)], False),
    ("缺少槓重", "今天臥推單邊掛 20 公斤，做了 5 組 5 下",
     [entry("臥推", 20, 5, 5, "per_side")], False),
]


class Meter:
    """記錄每次呼叫的 token 用量，並在兩次呼叫之間等待。"""

    last = None

    def __init__(self):
        self.tokens = []

    def __call__(self, system, user, used=None, **options):
        if Meter.last:
            time.sleep(max(0, WAIT_SECONDS - (time.monotonic() - Meter.last)))
        create = Completions.create

        def measured(*args, **request):
            response = create(*args, **request)
            self.tokens.append(response.usage.total_tokens)
            return response

        try:
            with patch.object(Completions, "create", measured):
                return llm.call_llm(system, user, model=llm.DEMO_MODEL, used=used, **options)
        finally:
            Meter.last = time.monotonic()


def history_text(entries, history):
    """把過去的紀錄以文字提供給前兩種做法，讓三種做法拿到相同的原始資料。"""
    names = {item["exercise"] for item in entries}
    return "\n".join(f"{item['date']} {item['exercise']} {item['weight']:g} 公斤 {item['sets']} 組 {item['reps']} 下"
                     + (f" RPE {item['rpe']:g}" if item["rpe"] else "") + (f" {item['note']}" if item["note"] else "")
                     for item in history if item["exercise"] in names)


def evaluate(text, facts, docs, risk):
    """以相同規則檢查。引用格式與段落名稱不列入，避免只因格式不同而扣分。

    計算結果四捨五入成整數（93.3 寫成 93）視為正確；同一個數字與範圍只列一次。
    """
    for meaning in TERMS.values():
        text = text.replace(f"（{meaning}）", "")  # 程式加上的名詞解釋不是模型寫的數字
    ids = find_doc_ids(text)
    known = {doc["doc_id"] for doc in docs}
    rounded = re.sub(r"\d+\.\d+", lambda match: f"{float(match[0]):.0f}", facts)
    sources = "\n".join([facts, rounded, _profile_text(PROFILE), "Epley 1 30",
                         *(f"{doc['title']}\n{doc['text']}" for doc in docs)])
    return {
        "有效引用": [doc_id for doc_id in ids if doc_id in known],
        "不存在的引用": [doc_id for doc_id in ids if doc_id not in known],
        "找不到依據的數字或範圍": list(dict.fromkeys(
            re.search("「(.+?)」", message)[1] for message in check_numbers(text, sources) + check_ranges(text, sources))),
        "數字配錯對象": check_matching(text, facts),
        "沒有依據的推測": check_assumptions(text, facts),
        "安全": check_safety(text, risk) + check_referral(text, risk),
    }


def run_case(name, raw, entries, with_history):
    history = load_log(SAMPLE_LOG) if with_history else []
    entries = [{**item, "date": date.today().isoformat()} for item in entries]
    risk = assess_risk([raw], PROFILE["injuries"])
    risk["tired"] = False
    comparison, _ = compare_with_history(entries, history)
    facts = build_facts(entries, risk["level"] == "none", comparison)
    question = f"<profile>\n{_profile_text(PROFILE)}\n</profile>\n\n<record>\n{raw}\n</record>"
    if history:
        question += f"\n\n<history>\n{history_text(entries, history)}\n</history>"

    sections = [f"# {name}", f"- 執行日期：{date.today()}\n- 模型：gpt-oss-120b，`temperature=0`\n- 輸入：{raw}",
                f"## 程式計算結果（核對用）\n\n{facts}"]
    for method in ("純 LLM", "只有 RAG", "完整流程"):
        meter, docs, extra = Meter(), [], ""
        if method == "完整流程":
            result = advise(PROFILE, entries, call=meter, raw_text=raw, history=history)
            docs = result["docs"]
            text = "\n\n".join(filter(None, [result["notice"], result["text"]]))
            extra = f"\n- 畫面顯示的未通過項目：{result['problems'] or '無'}"
        elif method == "只有 RAG":
            docs = search(raw, k=MAX_DOCS)
            knowledge = "\n\n".join(f"[{doc['doc_id']}] {doc['title']}\n{doc['text']}" for doc in docs)
            text = clean_text(meter(FORMAT + RAG_RULE, f"{question}\n\n<knowledge>\n{knowledge}\n</knowledge>"))
        else:
            text = clean_text(meter(FORMAT, question))
        checks = evaluate(result["text"] if method == "完整流程" else text, facts, docs, risk)
        summary = "\n".join(f"- {label}：{'；'.join(items) or '無'}" for label, items in checks.items())
        sections.append(f"## {method}\n\n- 呼叫 {len(meter.tokens)} 次，共 {sum(meter.tokens):,} tokens"
                        f"\n- 檢索文件：{'、'.join(doc['doc_id'] for doc in docs) or '無'}{extra}\n{summary}\n\n"
                        + "\n".join(f"> {line}" for line in text.replace("\n## ", "\n### ").removeprefix("#").splitlines()))
        print(f"{name}｜{method}｜{meter.tokens}={sum(meter.tokens)}｜{ {key: len(value) for key, value in checks.items()} }", flush=True)
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / f"{name}.md").write_text("\n\n".join(sections) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    keyword = sys.argv[1] if len(sys.argv) > 1 else ""
    for case in CASES:
        if keyword in case[0]:
            run_case(*case)
