"""模型切換的測試。不會呼叫 Groq。"""

import unittest
from unittest.mock import patch

from src.llm import DEMO_MODEL, DEV_MODEL, LLMError, LLMQuotaError, call_llm


class FakeHTTPError(Exception):
    def __init__(self, status):
        super().__init__("原始訊息 gsk_secret")
        self.status_code = status


class FakeClient:
    """依模型名稱回傳文字或丟出錯誤。"""

    def __init__(self, results):
        self.results = results
        self.called = []
        self.chat = self.completions = self

    def create(self, model, **options):
        self.called.append(model)
        result = self.results[model]
        if isinstance(result, Exception):
            raise result
        message = type("Message", (), {"content": result})
        return type("Response", (), {"choices": [type("Choice", (), {"message": message})]})


class FallbackTest(unittest.TestCase):
    def run_with(self, results, **options):
        client = FakeClient(results)
        used = []
        with patch("src.llm._get_client", return_value=client):
            try:
                reply = call_llm("s", "u", used=used, **options)
            except LLMError as error:
                reply = error
        return reply, client.called, used

    def test_uses_120b_first(self):
        reply, called, used = self.run_with({DEMO_MODEL: "好"})
        self.assertEqual((reply, called, used), ("好", [DEMO_MODEL], ["gpt-oss-120b"]))

    def test_falls_back_when_quota_is_reached(self):
        reply, called, used = self.run_with({DEMO_MODEL: FakeHTTPError(429), DEV_MODEL: "好"})
        self.assertEqual((reply, called, used), ("好", [DEMO_MODEL, DEV_MODEL], ["gpt-oss-20b"]))

    def test_other_errors_do_not_fall_back_or_leak(self):
        reply, called, _ = self.run_with({DEMO_MODEL: FakeHTTPError(401)})
        self.assertEqual(called, [DEMO_MODEL])
        self.assertIn("金鑰無效", str(reply))
        self.assertNotIn("gsk_", str(reply))

    def test_explicit_model_does_not_fall_back(self):
        reply, called, _ = self.run_with({DEMO_MODEL: FakeHTTPError(429)}, model=DEMO_MODEL)
        self.assertIsInstance(reply, LLMQuotaError)
        self.assertEqual(called, [DEMO_MODEL])


if __name__ == "__main__":
    unittest.main()
