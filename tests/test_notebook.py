"""檢查 demo.ipynb：上傳到 GitHub 的版本不可含金鑰，網頁格不可開公開網址或讀取個人紀錄。"""

import json
import os
import re
import sys
import types
import unittest
from unittest import mock
from pathlib import Path

NOTEBOOK = Path(__file__).resolve().parent.parent / "demo.ipynb"


def notebook_text():
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    return ["".join(cell["source"]) for cell in cells], NOTEBOOK.read_text(encoding="utf-8")


class NotebookTest(unittest.TestCase):
    def test_no_api_key(self):
        sources, raw = notebook_text()
        # Groq 金鑰以 gsk_ 開頭；程式碼與保存的執行結果都要檢查。
        self.assertNotRegex(raw, r"gsk_[A-Za-z0-9]{8,}")
        lines = [line for source in sources for line in source.splitlines() if line.startswith("SHARED_KEY")]
        self.assertEqual(lines, ['SHARED_KEY = ""'], "GitHub 版的 SHARED_KEY 必須保持空白")

    def run_key_cell(self, secrets):
        """用假的 Colab 密鑰執行「載入金鑰」格，回傳設定的金鑰。"""
        sources, _ = notebook_text()
        cell = next(source for source in sources if source.startswith("#@title 載入金鑰"))

        class FakeUserdata:
            @staticmethod
            def get(name):
                if name not in secrets:
                    raise KeyError(name)
                return secrets[name]

        colab = types.ModuleType("google.colab")
        colab.userdata = FakeUserdata
        google = types.ModuleType("google")
        google.colab = colab
        modules = {"google": google, "google.colab": colab}
        with mock.patch.dict(sys.modules, modules), mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch("getpass.getpass", return_value=""):
            scope = {"os": os, "IN_COLAB": True}
            exec(cell, scope)
            return os.environ.get("GROQ_API_KEY"), scope["HAS_KEY"]

    def test_key_cell_accepts_both_secret_names(self):
        self.assertEqual(self.run_key_cell({"GROQ_API_KEY": "fake-a"}), ("fake-a", True))
        self.assertEqual(self.run_key_cell({"Groq": "fake-b"}), ("fake-b", True))
        self.assertEqual(self.run_key_cell({"GROQ_API_KEY": "fake-a", "Groq": "fake-b"}), ("fake-a", True))
        self.assertEqual(self.run_key_cell({}), (None, False))

    def test_web_cell_is_private(self):
        sources, _ = notebook_text()
        web = [source for source in sources if "build_app(" in source]
        self.assertEqual(len(web), 1)
        self.assertIn("build_app(allow_private=False)", web[0])
        self.assertIn("launch_options(False)", web[0])
        self.assertNotRegex(web[0], r"share\s*=\s*True")


if __name__ == "__main__":
    unittest.main()
