"""Mac 當掉檢查：分別用幾種設定執行一次知識庫檢索，找出哪一種不會讓 Python 當掉。

執行方式（在專案資料夾，虛擬環境中）：python -m tests.mac_check
每種設定都在獨立的子程式中執行，某一種當掉時，其他設定仍會繼續測試。
不會呼叫 Groq，也不會讀取個人紀錄。
"""

import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 和網頁一樣，在背景執行緒中檢索。
SEARCH = """
import threading
result = {}
def run():
    from src.retriever import search
    result["docs"] = [doc["doc_id"] for doc in search("漸進超負荷")]
thread = threading.Thread(target=run)
thread.start()
thread.join()
print("取回文件：", result.get("docs"))
"""

VARIANTS = [
    # src/retriever.py 已在 Mac 上先載入 PyTorch，A 正常即代表修正有效。
    ("A 目前的程式", {}, ""),
    ("B 先載入 PyTorch 再載入 FAISS（已採用）", {}, "import torch, sentence_transformers\n"),
    ("C 只用一個核心計算", {"OMP_NUM_THREADS": "1"}, ""),
    ("D 允許兩份 OpenMP", {"KMP_DUPLICATE_LIB_OK": "TRUE"}, ""),
]


def main():
    print(f"系統：{platform.platform()}，Python {platform.python_version()}")
    for name, env, prefix in VARIANTS:
        print(f"\n=== {name} ===", flush=True)
        try:
            done = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", prefix + SEARCH], cwd=ROOT,
                env={**os.environ, **env}, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=600,
            )
        except subprocess.TimeoutExpired:
            print("結果：超過 10 分鐘沒有完成")
            continue
        if done.returncode == 0:
            print("結果：正常 ", done.stdout.strip())
        else:
            print(f"結果：當掉或出錯（代碼 {done.returncode}）")
            print("\n".join(done.stderr.strip().splitlines()[-6:]))


if __name__ == "__main__":
    main()
