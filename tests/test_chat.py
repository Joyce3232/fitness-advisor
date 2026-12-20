"""「問健身顧問」的測試：使用假的模型與檢索，不呼叫 Groq。"""

import unittest

from src.advisor import SAFETY_QUERIES
from src.chat import NO_DATA, OFF_TOPIC, SAFETY_FAILED, ChatError, answer, format_answer
from src.llm import LLMError

DOCS = {
    "doc_001": {"doc_id": "doc_001", "title": "漸進超負荷", "text": "能比目標次數多做 1～2 下時，可以增加 2～10% 的重量。",
                "source_title": "ACSM 2009", "source_url": "https://example.com/1"},
    "doc_005": {"doc_id": "doc_005", "title": "RPE 自覺費力程度", "text": "RPE 以 1～10 表示費力程度，10 代表已盡全力。",
                "source_title": "RPE 介紹", "source_url": "https://example.com/5"},
    "doc_017": {"doc_id": "doc_017", "title": "疼痛與就醫", "text": "關節疼痛時應停止動作並諮詢醫師或物理治療師。",
                "source_title": "疼痛指引", "source_url": "https://example.com/17"},
    "doc_018": {"doc_id": "doc_018", "title": "受傷後恢復", "text": "依專業人員的意見逐步恢復訓練。",
                "source_title": "恢復指引", "source_url": "https://example.com/18"},
}


class FakeSearch:
    def __init__(self):
        self.queries = []

    def __call__(self, query):
        self.queries.append(query)
        if query in SAFETY_QUERIES:
            return [DOCS["doc_017"] if query == SAFETY_QUERIES[0] else DOCS["doc_018"], DOCS["doc_001"]]
        return [DOCS["doc_005"], DOCS["doc_001"]]


class FakeCall:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.users = []

    def __call__(self, system, user, used=None):
        self.users.append(user)
        if used is not None:
            used.append("gpt-oss-120b")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class AnswerTest(unittest.TestCase):
    def test_answer_with_citation_passes(self):
        call, search = FakeCall("RPE 用 1～10 表示費力程度，10 代表已盡全力 [doc_005]。"), FakeSearch()
        result = answer("RPE 是什麼？", call=call, search=search)
        self.assertEqual(result["problems"], {})
        self.assertEqual([doc["doc_id"] for doc in result["references"]], ["doc_005"])
        self.assertEqual(search.queries, ["RPE 是什麼？"])
        self.assertIn("<question>\nRPE 是什麼？\n</question>", call.users[0])
        self.assertIn("doc_005", format_answer(result))

    def test_wrong_citation_or_number_is_rewritten(self):
        call = FakeCall("RPE 分成 1～20 [doc_009]。", "RPE 用 1～10 表示費力程度 [doc_005]。")
        result = answer("RPE 是什麼？", call=call, search=FakeSearch())
        self.assertEqual(len(call.users), 2)
        self.assertIn("doc_009", call.users[1])
        self.assertIn("1～20", call.users[1])
        self.assertEqual(result["problems"], {})

    def test_missing_citation_is_a_problem(self):
        call = FakeCall(*["RPE 代表費力程度。"] * 3)
        result = answer("RPE 是什麼？", call=call, search=FakeSearch())
        self.assertEqual(len(call.users), 3)  # 最多重做 2 次
        self.assertIn("引用", result["problems"])
        self.assertIn("請小心參考", format_answer(result))

    def test_half_width_tilde_is_replaced(self):
        result = {"text": "回答", "references": [], "problems": {"數字": ["「8~10 下」", "「2~3 組」"]}, "used": []}
        self.assertNotIn("~", format_answer(result))

    def test_advice_numbers_are_allowed(self):
        advice = "## 訓練建議\n下次重量改為單手約 12.2～13.2 kg，每組 10 下。"
        call = FakeCall("因為你比目標多做了 1 下，所以建議改為 12.2～13.2 kg [doc_001]。")
        result = answer("為什麼建議加重？", advice, call=call, search=FakeSearch())
        self.assertEqual(result["problems"], {})
        self.assertIn(advice, call.users[0])

    def test_fixed_replies_need_no_citation(self):
        for reply in (NO_DATA, OFF_TOPIC):
            result = answer("今天天氣如何？", call=FakeCall(reply), search=FakeSearch())
            self.assertEqual((result["text"], result["problems"], result["references"]), (reply, {}, []))

    def test_severe_symptom_skips_model(self):
        call = FakeCall()
        result = answer("練完胸痛而且呼吸困難怎麼辦？", call=call, search=FakeSearch())
        self.assertEqual(call.users, [])
        self.assertIn("119", result["text"])

    def test_pain_uses_safety_docs_and_blocks_increase(self):
        search = FakeSearch()
        call = FakeCall(*["膝蓋痛時可以增加重量 [doc_017]，也請諮詢醫師。"] * 3)
        result = answer("膝蓋痛還可以深蹲嗎？", call=call, search=search)
        self.assertEqual(search.queries, list(SAFETY_QUERIES))
        self.assertIn("使用者提到不適", call.users[0])
        self.assertIn("膝蓋痛", result["text"])  # 程式的提醒仍然顯示
        self.assertIn(SAFETY_FAILED, result["text"])
        self.assertNotIn("增加重量", result["text"])
        self.assertEqual(result["references"], [])

    def test_pain_answer_needs_referral(self):
        call = FakeCall("先停止會痛的動作 [doc_017]。", "先停止會痛的動作，並諮詢醫師或物理治療師 [doc_017]。")
        result = answer("肩膀痛怎麼辦？", call=call, search=FakeSearch())
        self.assertEqual(len(call.users), 2)
        self.assertEqual(result["problems"], {})
        self.assertTrue(result["text"].startswith("**⚠️ 你的問題提到"))

    def test_question_is_checked(self):
        for question in ("", "   ", "問" * 201):
            with self.assertRaises(ChatError):
                answer(question, call=FakeCall(), search=FakeSearch())

    def test_model_error_on_first_try_is_raised(self):
        with self.assertRaises(LLMError):
            answer("RPE 是什麼？", call=FakeCall(LLMError("額度不足")), search=FakeSearch())

    def test_model_error_on_retry_keeps_draft(self):
        call = FakeCall("RPE 代表費力程度。", LLMError("額度不足"))
        result = answer("RPE 是什麼？", call=call, search=FakeSearch())
        self.assertIn("RPE", result["text"])
        self.assertIn("引用", result["problems"])


if __name__ == "__main__":
    unittest.main()
