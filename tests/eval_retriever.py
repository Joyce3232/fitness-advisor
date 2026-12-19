"""以實際的 embedding 模型，檢查正確文件是否出現在前 3 名。

執行方式：
    python -m src.retriever --draft    先建立測試用索引
    python -m tests.eval_retriever     加上 --official 改用正式索引
"""

import json
import sys
from pathlib import Path

from src.retriever import TOP_K, search


def main():
    draft = "--official" not in sys.argv
    cases = json.loads((Path(__file__).parent / "retrieval_cases.json").read_text(encoding="utf-8"))
    first = hits = 0
    for case in cases:
        ids = [doc["doc_id"] for doc in search(case["query"], draft=draft)]
        found = any(doc_id in case["expected"] for doc_id in ids)
        hits += found
        first += ids[0] in case["expected"]
        print(f"{'○' if found else '✗'} {case['query']}\n   預期 {case['expected']}，實際 {ids}")
    print(f"\n前 {TOP_K} 名命中：{hits}/{len(cases)}\n第 1 名命中：{first}/{len(cases)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
