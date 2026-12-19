"""RAG 檢索：將知識文件做成 FAISS 索引，並找出與問題最相關的文件。

建立索引：
    python -m src.retriever            只收錄 verified: true 的文件（正式使用）
    python -m src.retriever --draft    收錄所有文件，只用於測試檢索
"""

import hashlib
import json
import sys
from functools import lru_cache
from pathlib import Path

if sys.platform == "darwin":
    # Mac：PyTorch 與 FAISS 各帶一份 OpenMP，先載入 FAISS 時檢索會讓 Python 當掉，
    # 因此先載入 PyTorch（以 tests/mac_check.py 在 Mac 實測）。
    import torch  # noqa: F401
    import sentence_transformers  # noqa: F401

import faiss
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "knowledge" / "docs"
INDEX_DIR = ROOT / "knowledge" / "index"

# 建立索引與查詢必須使用同一個模型與版本。
MODEL_NAME = "google/embeddinggemma-2"
MODEL_REVISION = "f9972ac22e696a105c482202646979e33e4b5a1e"
QUERY_TEMPLATE = "task: search result | query: {query}"
DOC_TEMPLATE = "title: {title} | text: {text}"
TOP_K = 3

DOC_FIELDS = ("doc_id", "title", "source_title", "source_url", "accessed", "verified")


class RetrieverError(Exception):
    """無法檢索。訊息可以直接顯示給使用者。"""


def load_docs(folder=DOCS_DIR, include_drafts=False):
    """讀取知識文件。預設只回傳使用者已核對（verified: true）的文件。"""
    docs = [parse_doc(path.read_text(encoding="utf-8"), path.name)
            for path in sorted(Path(folder).glob("*.md"))]
    ids = [doc["doc_id"] for doc in docs]
    if len(ids) != len(set(ids)):
        raise RetrieverError("知識文件的 doc_id 重複。")
    return [doc for doc in docs if include_drafts or doc["verified"]]


def parse_doc(content, name="文件"):
    """拆出開頭的屬性與內文。"""
    parts = content.replace("\r\n", "\n").split("---\n", 2)
    if len(parts) != 3 or parts[0].strip():
        raise RetrieverError(f"{name} 缺少開頭的屬性區塊。")
    doc = {}
    for line in parts[1].splitlines():
        key, separator, value = line.partition(":")
        if separator:
            value = value.strip()
            # 標題含有冒號時需要用引號包住，才是正確的 YAML。
            if len(value) >= 2 and value[0] == value[-1] == '"':
                value = value[1:-1]
            doc[key.strip()] = value
    missing = [field for field in DOC_FIELDS if not doc.get(field)]
    if missing:
        raise RetrieverError(f"{name} 缺少屬性：{'、'.join(missing)}")
    if doc["verified"] not in ("true", "false"):
        raise RetrieverError(f"{name} 的 verified 只能是 true 或 false。")
    doc["verified"] = doc["verified"] == "true"
    doc["text"] = parts[2].strip()
    return doc


@lru_cache(maxsize=1)
def _get_model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODEL_NAME, revision=MODEL_REVISION, device="cpu")


def embed(texts):
    """將文字轉成已正規化的向量，內積即為餘弦相似度。"""
    vectors = _get_model().encode(texts, normalize_embeddings=True)
    return np.asarray(vectors, dtype="float32")


def _index_folder(draft):
    return INDEX_DIR / ("draft" if draft else "verified")


def _fingerprint(docs):
    """文件與模型的指紋，用來發現內容修改後沒有重建索引。"""
    content = json.dumps([MODEL_NAME, MODEL_REVISION, DOC_TEMPLATE, docs], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def build_index(draft=False, embed=embed):
    """建立並儲存索引，回傳收錄的文件數。"""
    docs = load_docs(DOCS_DIR, include_drafts=draft)
    if not docs:
        raise RetrieverError("沒有已核對的知識文件。請先依 knowledge/核對清單.md 完成核對。")
    vectors = embed([DOC_TEMPLATE.format(title=doc["title"], text=doc["text"]) for doc in docs])
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)

    folder = _index_folder(draft)
    folder.mkdir(parents=True, exist_ok=True)
    # FAISS 在 Windows 無法直接寫入中文路徑，因此先轉成位元組再由 Python 寫入。
    (folder / "index.faiss").write_bytes(faiss.serialize_index(index).tobytes())
    config = {
        "model": MODEL_NAME,
        "revision": MODEL_REVISION,
        "fingerprint": _fingerprint(docs),
        "doc_ids": [doc["doc_id"] for doc in docs],
    }
    (folder / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(docs)


def search(query, k=TOP_K, draft=False, embed=embed):
    """找出最相關的 k 篇文件。score 只用於排序，不代表正確率。"""
    folder = _index_folder(draft)
    if not (folder / "index.faiss").exists():
        raise RetrieverError("還沒有建立知識庫索引，請先執行 python -m src.retriever。")
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    docs = load_docs(DOCS_DIR, include_drafts=draft)
    if config["fingerprint"] != _fingerprint(docs):
        raise RetrieverError("知識文件修改後還沒有重建索引，請先執行 python -m src.retriever。")

    data = np.frombuffer((folder / "index.faiss").read_bytes(), dtype="uint8")
    index = faiss.deserialize_index(data)
    scores, positions = index.search(embed([QUERY_TEMPLATE.format(query=query)]), min(k, len(docs)))
    return [{**docs[position], "score": float(score)} for score, position in zip(scores[0], positions[0])]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    use_draft = "--draft" in sys.argv
    try:
        count = build_index(draft=use_draft)
    except RetrieverError as error:
        sys.exit(f"[失敗] {error}")
    print(f"[完成] 已建立{'測試用' if use_draft else '正式'}索引，共 {count} 篇文件。")
