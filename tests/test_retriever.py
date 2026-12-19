"""檢索模組的測試。以假的向量測試程式邏輯，不會載入 embedding 模型。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from src import retriever
from src.retriever import RetrieverError, build_index, load_docs, parse_doc, search

WORDS = ["休息", "睡眠", "重量"]


def fake_embed(texts):
    """依關鍵字出現與否產生向量，方便預測排序。"""
    vectors = np.array([[1.0 + 5 * (word in text) for word in WORDS] for text in texts], dtype="float32")
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def make_doc(number, title, verified="true"):
    return (
        f"---\ndoc_id: doc_{number:03}\ntitle: {title}\nsource_title: Test: A Study\n"
        f"source_url: https://example.com/a\naccessed: 2026-12-13\nverified: {verified}\n---\n\n內文\n"
    )


class RetrieverTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="中文路徑")
        self.addCleanup(folder.cleanup)
        self.docs = Path(folder.name) / "docs"
        self.docs.mkdir()
        for name, value in (("DOCS_DIR", self.docs), ("INDEX_DIR", Path(folder.name) / "index")):
            patcher = patch.object(retriever, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.write(1, "休息")
        self.write(2, "睡眠")
        self.write(3, "重量", verified="false")

    def write(self, number, title, **options):
        (self.docs / f"doc_{number:03}.md").write_text(make_doc(number, title, **options), encoding="utf-8")

    def test_parse_doc(self):
        doc = parse_doc(make_doc(1, "休息"))
        self.assertEqual(doc["source_title"], "Test: A Study")
        self.assertEqual(doc["source_url"], "https://example.com/a")
        self.assertIs(doc["verified"], True)
        self.assertEqual(doc["text"], "內文")

    def test_quoted_title(self):
        self.assertEqual(parse_doc(make_doc(1, '"休息：A: B"'))["title"], "休息：A: B")

    def test_invalid_docs(self):
        for content in ("沒有屬性", make_doc(1, ""), make_doc(1, "休息", verified="yes")):
            with self.subTest(content=content), self.assertRaises(RetrieverError):
                parse_doc(content)

    def test_duplicate_id(self):
        (self.docs / "copy.md").write_text(make_doc(1, "休息"), encoding="utf-8")
        with self.assertRaises(RetrieverError):
            load_docs(self.docs)

    def test_official_index_excludes_drafts(self):
        self.assertEqual(build_index(embed=fake_embed), 2)
        results = search("重量", embed=fake_embed)
        self.assertNotIn("doc_003", [doc["doc_id"] for doc in results])

    def test_draft_index_and_ranking(self):
        self.assertEqual(build_index(draft=True, embed=fake_embed), 3)
        results = search("重量", k=1, draft=True, embed=fake_embed)
        self.assertEqual([doc["doc_id"] for doc in results], ["doc_003"])

    def test_no_verified_docs(self):
        self.write(1, "休息", verified="false")
        self.write(2, "睡眠", verified="false")
        with self.assertRaisesRegex(RetrieverError, "核對"):
            build_index(embed=fake_embed)

    def test_index_must_exist_and_be_current(self):
        with self.assertRaisesRegex(RetrieverError, "還沒有建立"):
            search("休息", embed=fake_embed)
        build_index(embed=fake_embed)
        self.write(1, "休息時間")
        with self.assertRaisesRegex(RetrieverError, "重建索引"):
            search("休息", embed=fake_embed)


class KnowledgeFilesTest(unittest.TestCase):
    def test_real_docs_are_valid(self):
        docs = load_docs(include_drafts=True)
        self.assertTrue(10 <= len(docs) <= 20)
        for doc in docs:
            self.assertTrue(doc["source_url"].startswith("https://"), doc["doc_id"])
            self.assertTrue(doc["text"], doc["doc_id"])
            for key in doc:
                if key.startswith("source") and key.endswith("_url"):
                    self.assertTrue(doc[key].startswith("https://"), (doc["doc_id"], key))
                    self.assertTrue(doc.get(key.replace("_url", "_title")), (doc["doc_id"], key))


if __name__ == "__main__":
    unittest.main()
