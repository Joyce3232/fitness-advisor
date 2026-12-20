"""建議模組的測試。以假的模型與檢索結果測試流程，不會呼叫 Groq。"""

import json
import unittest

from src.advisor import (
    AdvisorError, MAX_DOCS, advise, build_facts, build_queries, cited_docs, clean_text, describe_checks, explain_terms,
    format_references, make_plan, missing_profile, next_session, retrieve,
)
from src.checks import assess_risk
from src.llm import LLMError, LLMFormatError

PROFILE = {"goal": "增肌", "experience": "新手", "days_per_week": 3, "equipment": ["槓鈴"], "injuries": "無"}


def make_entry(**changes):
    entry = {"date": "2026-12-13", "exercise": "臥推", "weight": 60, "unit": "kg", "load_type": "total",
             "bar_weight_kg": None, "reps": 8, "sets": 4, "rpe": None, "note": ""}
    return {**entry, **changes}


def make_doc(number, **changes):
    return {"doc_id": f"doc_{number:03}", "title": f"標題{number}", "text": "內文", "source_title": "來源",
            "source_url": "https://example.com/1", **changes}


def plan_reply(basis=("doc_001",), count=1):
    return json.dumps({"points": [{"topic": "重點", "advice": "說明", "basis": list(basis)}] * count})


def queries_for(entry, **profile):
    profile = {**PROFILE, **profile}
    return build_queries(profile, [entry], assess_risk([entry["note"]], profile["injuries"]))


GOOD = "## 本次表現\n臥推 4 組 8 下。\n## 訓練建議\n1. 維持 60 公斤[doc_001]。\n## 安全提醒\n疼痛時停止，並諮詢醫師。"


class FakeCall:
    """依序回傳準備好的內容，並記錄每次收到的訊息。"""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.users = []

    def __call__(self, system, user, json_mode=False, used=None):
        self.users.append(user)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class ProfileTest(unittest.TestCase):
    def test_missing_fields_are_listed(self):
        self.assertEqual(missing_profile(PROFILE), [])
        self.assertEqual(len(missing_profile({})), 5)
        self.assertEqual(len(missing_profile({**PROFILE, "injuries": "", "equipment": []})), 2)


class FactsTest(unittest.TestCase):
    def test_numbers_come_from_calculator(self):
        facts = build_facts([make_entry(), make_entry(exercise="深蹲", weight=80, reps=5, sets=5)])
        for text in ("估算 1RM 的 79%", "估算 1RM 的 86%", "1920.0 kg", "76.0 kg（總重）", "2000.0 kg", "93.3 kg（總重）", "合計訓練量：3920.0 kg"):
            self.assertIn(text, facts)

    def test_missing_values_are_not_invented(self):
        facts = build_facts([make_entry(load_type="per_side", weight=20)])
        self.assertIn("缺少槓重", facts)
        self.assertIn("無法計算", facts)
        self.assertNotIn("槓重 20", facts)


class QueryTest(unittest.TestCase):
    def test_queries_follow_analysis(self):
        cases = [
            ({}, {}, "增加重量", "deload"),
            ({}, {"rpe": 9}, "deload", "增加重量"),
            ({}, {"note": "今天很累"}, "deload", "增加重量"),
            ({}, {"note": "肩膀有點痛"}, "受傷疼痛", None),
            ({"injuries": "膝蓋舊傷"}, {}, "受傷疼痛", "增加重量"),
            ({}, {"note": "頭暈"}, "受傷疼痛", "增加重量"),
        ]
        for profile, entry, expected, unexpected in cases:
            with self.subTest(profile=profile, entry=entry):
                text = " ".join(queries_for(make_entry(**entry), **profile))
                self.assertIn(expected, text)
                if unexpected:
                    self.assertNotIn(unexpected, text)

    def test_pain_only_uses_safety_queries(self):
        queries = queries_for(make_entry(note="肩膀有點痛"))
        self.assertEqual(len(queries), 2)
        docs = retrieve(queries, lambda query: [make_doc(15), make_doc(3)] if "差別" in query else [make_doc(16)])
        self.assertEqual([doc["doc_id"] for doc in docs], ["doc_015", "doc_016"])

    def test_raw_record_is_not_used(self):
        text = " ".join(queries_for(make_entry(note="秘密備註")))
        self.assertNotIn("秘密備註", text)
        self.assertNotIn("臥推", text)

    def test_first_results_are_kept_for_every_query(self):
        results = {"a": [make_doc(n) for n in (1, 2, 3)], "b": [make_doc(n) for n in (1, 4, 5)],
                   "c": [make_doc(n) for n in (6, 7, 8)]}
        docs = retrieve(["a", "b", "c"], results.get)
        self.assertEqual([doc["doc_id"][-1] for doc in docs], ["1", "6", "2", "4", "7", "3"])
        self.assertEqual(len(docs), MAX_DOCS)


class PlanTest(unittest.TestCase):
    def test_retry_with_reason(self):
        call = FakeCall(LLMFormatError("x"), plan_reply(["doc_999"]), plan_reply())
        self.assertEqual(make_plan("c", {"doc_001"}, call)[0]["basis"], ["doc_001"])
        self.assertIn("JSON", call.users[1])
        self.assertIn("文件編號", call.users[2])

    def test_stops_after_two_retries(self):
        for reply in ("不是 JSON", "{}", "[]", plan_reply([]), plan_reply(count=4), plan_reply(count=0)):
            call = FakeCall(*[reply] * 5)
            with self.subTest(reply=reply), self.assertRaises(AdvisorError):
                make_plan("c", {"doc_001"}, call)
            self.assertEqual(len(call.users), 3)


class AdviseTest(unittest.TestCase):
    def test_two_calls_with_full_context(self):
        call = FakeCall(plan_reply(), GOOD)
        result = advise(PROFILE, [make_entry()], call, lambda query: [make_doc(1)])
        self.assertEqual(len(call.users), 2)
        for user in call.users:
            for text in ("增肌", "1920.0 kg", "[doc_001] 標題1"):
                self.assertIn(text, user)
        self.assertEqual([doc["doc_id"] for doc in result["references"]], ["doc_001"])
        self.assertEqual(result["problems"], {})

    def run_advise(self, *replies, entry=None, **options):
        call = FakeCall(*replies)
        return call, advise(PROFILE, [entry or make_entry()], call, lambda query: [make_doc(1)], **options)

    def test_rewrites_with_reasons(self):
        bad = GOOD.replace("60 公斤", "99 公斤") + "[doc_009]"
        call, result = self.run_advise(plan_reply(), bad, GOOD)
        self.assertEqual(result["problems"], {})
        self.assertIn("99 公斤", call.users[2])
        self.assertIn("引用編號 doc_009", call.users[2])

    def test_missing_plateau_is_rewritten(self):
        history = [make_entry(date=f"2026-12-{day:02}") for day in (1, 4, 7)]
        fixed = GOOD.replace("8 下。", "8 下。最近 3 次都沒有超過最佳成績，臥推可能停滯。")
        call, result = self.run_advise(plan_reply(), GOOD, fixed, history=history)
        self.assertEqual(result["problems"], {})
        self.assertIn("臥推可能停滯", result["text"])
        self.assertIn("沒有完整說明臥推可能停滯", call.users[-1])

        # 重寫 2 次後仍沒有寫時，保留建議並列出問題。
        _, result = self.run_advise(plan_reply(), GOOD, GOOD, GOOD, history=history)
        self.assertTrue(result["text"])
        self.assertIn("完整性", result["problems"])

    def test_stops_after_two_rewrites_and_keeps_best(self):
        bad, worse = GOOD.replace("60 公斤", "99 公斤"), GOOD.replace("60 公斤", "99 公斤 88 下")
        call, result = self.run_advise(plan_reply(), worse, bad, worse, GOOD)
        self.assertEqual(len(call.users), 4)
        self.assertEqual(list(result["problems"]), ["數字"])
        self.assertNotIn("88", result["text"])

    def test_model_failure_during_rewrite_keeps_draft(self):
        _, result = self.run_advise(plan_reply(), GOOD.replace("60 公斤", "99 公斤"), LLMError("額度不足"))
        self.assertIn("99 公斤", result["text"])
        self.assertIn("數字", result["problems"])

    def test_unsafe_advice_is_hidden(self):
        unsafe = GOOD.replace("維持 60 公斤", "增加重量")
        _, result = self.run_advise(plan_reply(), *[unsafe] * 3, entry=make_entry(note="肩膀痛"))
        self.assertEqual((result["text"], result["references"]), ("", []))
        self.assertIn("安全模式", result["notice"])

    def test_unsafe_plan_is_redone(self):
        unsafe = json.dumps({"points": [{"topic": "加重", "advice": "增加重量", "basis": ["doc_001"]}]})
        call, _ = self.run_advise(unsafe, plan_reply(), GOOD, entry=make_entry(note="肩膀痛"))
        self.assertIn("安全模式下不可", call.users[1])
        self.assertNotIn("9～10 下", call.users[0])

    def test_tired_user_is_not_told_to_increase(self):
        more = GOOD.replace("維持 60 公斤", "增加次數")
        for changes in ({"rpe": 9}, {"note": "這週睡不好"}):
            with self.subTest(changes=changes):
                call, result = self.run_advise(plan_reply(), more, GOOD, entry=make_entry(**changes))
                self.assertIn("很疲勞", call.users[2])
                self.assertEqual(result["problems"], {})

    def test_next_session_is_added_before_safety(self):
        _, result = self.run_advise(plan_reply(), GOOD)
        text = result["text"]
        self.assertLess(text.index("## 訓練建議"), text.index("## 下次訓練怎麼做"))
        self.assertLess(text.index("## 下次訓練怎麼做"), text.index("## 安全提醒"))
        self.assertIn("- **臥推**：60 kg，4 組，每組 9～10 下；做不到就維持 8 下", text)

    def test_next_session_does_not_increase_when_tired_or_unsafe(self):
        _, result = self.run_advise(plan_reply(), GOOD, entry=make_entry(rpe=9))
        self.assertIn("- **臥推**：60 kg，4 組，每組 8 下", result["text"])
        self.assertNotIn("9～10", result["text"])
        _, result = self.run_advise(plan_reply(), GOOD, entry=make_entry(note="肩膀痛"))
        section = result["text"].split("## 下次訓練怎麼做")[1].split("## 安全提醒")[0]
        self.assertIn("不安排", section)
        self.assertNotIn("kg", section)

    def test_target_reps_switches_to_more_weight(self):
        entries = [make_entry(reps=17, sets=3, weight=22.5), make_entry(exercise="深蹲", reps=16, sets=3)]
        text = next_session(entries, target_reps=16)
        self.assertIn("- **臥推**：22.5 kg，3 組，這次每組 17 下，已超過目標 16 下；下次重量改為約 22.9～24.8 kg，每組 16 下", text)
        self.assertIn("- **深蹲**：60 kg，3 組，每組 17～18 下", text)
        self.assertIn("doc_001", text)
        self.assertNotIn("目標 16 下；下次重量", next_session(entries, allow_increase=False, target_reps=16))
        self.assertNotIn("下次重量", next_session(entries))  # 沒有設定目標次數時維持原本的規則
        facts = build_facts(entries, target_reps=16)
        self.assertIn("下次可以把重量增加 2～10%，約 22.9～24.8 kg，每組回到 16 下", facts)
        self.assertNotIn("18～19 下", facts)

    def test_target_reps_reaches_model_and_text(self):
        call = FakeCall(plan_reply(), GOOD)
        result = advise({**PROFILE, "target_reps": 7}, [make_entry()], call, lambda query: [make_doc(1)])
        self.assertIn("每組目標次數：7 下", call.users[0])
        self.assertIn("下次重量改為約 61.2～66.0 kg，每組 7 下", result["text"])
        call = FakeCall(plan_reply(), GOOD)
        advise(PROFILE, [make_entry()], call, lambda query: [make_doc(1)])
        self.assertIn("每組目標次數：未填寫", call.users[0])

    def test_next_session_uses_latest_day_and_merges_sets(self):
        entries = [make_entry(date="2026-12-01", reps=5), make_entry(sets=1), make_entry(sets=1),
                   make_entry(sets=1, reps=6), make_entry(exercise="啞鈴肩推", load_type="per_hand", weight=12, sets=None),
                   make_entry(exercise="伏地挺身", load_type="bodyweight", weight=None, reps=None)]
        text = next_session(entries)
        self.assertIn("- **臥推**：60 kg，2 組，每組 9～10 下", text)
        self.assertIn("- **臥推**：60 kg，1 組，每組 7～8 下", text)
        self.assertNotIn("6～7", text)  # 12-01 不是最後一次
        self.assertIn("- **啞鈴肩推**：單手 12 kg，組數未記錄", text)
        self.assertIn("- **伏地挺身**：徒手，4 組，次數未記錄", text)

    def test_unsafe_text_has_no_next_session(self):
        unsafe = GOOD.replace("維持 60 公斤", "增加重量")
        _, result = self.run_advise(plan_reply(), *[unsafe] * 3, entry=make_entry(note="肩膀痛"))
        self.assertEqual(result["text"], "")

    def test_severe_symptom_does_not_call_model(self):
        for options in ({"entry": make_entry(note="胸痛")}, {"raw_text": "臥推 60 公斤，胸口悶"}):
            with self.subTest(options=options):
                call, result = self.run_advise(**options)
                self.assertEqual(call.users, [])
                self.assertIn("119", result["blocked"])
                self.assertEqual(result["text"], "")

    def test_incomplete_profile_does_not_call_model(self):
        call = FakeCall()
        with self.assertRaisesRegex(AdvisorError, "訓練目標"):
            advise({**PROFILE, "goal": None}, [make_entry()], call, lambda query: [])
        self.assertEqual(call.users, [])

    def test_special_characters_are_normalized(self):
        self.assertEqual(clean_text("【doc_001、doc_002】"), "[doc_001][doc_002]")
        self.assertEqual(clean_text("共 3\u202f920\u00a0kg，2\u20113 分鐘"), "共 3920 kg，2-3 分鐘")

    def test_half_width_tilde_never_becomes_strikethrough(self):
        # 兩個半形 ~ 會被 Markdown 當成刪除線，「加重 2~10%」曾經顯示成「加重 210%」。
        self.assertEqual(clean_text("做 8~9 下，再加重 2~10%"), "做 8～9 下，再加重 2～10%")
        message = describe_checks({"text": "建議", "problems": {"數字": ["範圍「8~10 下」", "範圍「2~3 組」"]}})
        self.assertNotIn("~", message)
        self.assertIn("8～10 下", message)

    def test_terms_are_explained_once(self):
        text = explain_terms("估算 1RM 為 76。1RM 是估計值，RPE（費力程度）為 8，RPE 很重要。")
        self.assertEqual(text.count("估計只能舉起 1 下"), 1)
        self.assertNotIn("10 為盡全力", text)

    def test_all_sources_are_listed(self):
        doc = make_doc(1, source2_title="第二來源", source2_url="https://example.com/2")
        text = format_references(cited_docs("[doc_001] [doc_001]", [doc]))
        self.assertEqual(text.count("doc_001"), 1)
        self.assertIn("https://example.com/1", text)
        self.assertIn("https://example.com/2", text)


if __name__ == "__main__":
    unittest.main()
