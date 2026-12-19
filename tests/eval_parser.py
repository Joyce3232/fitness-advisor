"""實際呼叫 LLM，計算各欄位的解析正確率。會消耗 Groq 額度，因此不會被 unittest 自動執行。

執行方式：
    python -m tests.eval_parser            調整 prompt 用的測試句
    python -m tests.eval_parser holdout    保留句，只用來確認結果，不依照它調整 prompt
    加上 --demo 改用展示用的 120b 模型
"""

import json
import sys
import time
from datetime import date
from pathlib import Path

from src.llm import DEMO_MODEL, DEV_MODEL, LLMError
from src.parser import FIELDS, ParseError, parse_text

FOLDER = Path(__file__).parent
WAIT_SECONDS = 12  # 避免超過免費額度的每分鐘上限


def field_correct(name, expected, actual):
    if name == "note":
        words = expected["note_contains"]
        # 沒有預期備註時，備註必須是空的。
        return all(word in actual["note"] for word in words) if words else actual["note"] == ""
    return expected[name] == actual[name]


def main():
    group = "holdout" if "holdout" in sys.argv else "main"
    model = DEMO_MODEL if "--demo" in sys.argv else DEV_MODEL
    data = json.loads((FOLDER / "parse_cases.json").read_text(encoding="utf-8"))
    today = date.fromisoformat(data["today"])

    correct = dict.fromkeys(FIELDS, 0)
    total = count_ok = perfect = 0
    failures = []
    cases = data[group]
    for number, case in enumerate(cases, start=1):
        if number > 1:
            time.sleep(WAIT_SECONDS)
        expected = case["expected"]
        try:
            actual, _ = parse_text(case["text"], today=today, model=model)
        except (LLMError, ParseError) as error:
            actual = []
            failures.append(f"{number}. {case['text']}\n   執行失敗：{error}")

        same_count = len(expected) == len(actual)
        count_ok += same_count
        wrong = [] if same_count else [f"筆數應為 {len(expected)}，實際為 {len(actual)}"]
        for index, item in enumerate(expected):
            total += 1
            for name in FIELDS:
                # 缺少的筆數視為所有欄位都錯。
                if index < len(actual) and field_correct(name, item, actual[index]):
                    correct[name] += 1
                elif index < len(actual):
                    target = item["note_contains"] if name == "note" else item[name]
                    wrong.append(f"{name} 應為 {target!r}，實際為 {actual[index][name]!r}")
        if wrong:
            failures.append(f"{number}. {case['text']}\n   " + "\n   ".join(wrong))
        else:
            perfect += 1

    lines = [f"模型：{model}", f"測試句：{group}，共 {len(cases)} 句、{total} 筆資料",
             f"整句完全正確：{perfect}/{len(cases)}", f"筆數正確：{count_ok}/{len(cases)}"]
    lines += [f"{name}：{value}/{total}（{value / total:.0%}）" for name, value in correct.items()]
    lines += ["", "錯誤內容：", *(failures or ["無"])]
    print("\n".join(lines))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
