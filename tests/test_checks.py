"""安全判斷與檢查 2 的測試，不會呼叫 Groq。"""

import re
import unittest

from src.checks import (
    assess_risk, caution_message, check_advice, check_assumptions, check_citations, check_complete, check_exercises, check_matching,
    check_numbers, check_performance, check_plateau_mentioned, check_plateau_claims, check_ranges, check_safety, severe_message,
)

SAFE = {"level": "none", "words": [], "session": False, "unsure": False}
CAUTION = {"level": "caution", "words": ["肩膀痛"], "session": True, "unsure": False}
FACTS = (
    "- 2026-12-13 臥推，重量 60 kg，4 組，每組 8 下，RPE 8，這個重量約為估算 1RM 的 79%\n"
    "- 2026-12-13 臥推 總計：訓練量 1920.0 kg，估算 1RM 76.0 kg（總重）"
)
PROFILE = "訓練目標：增肌\n每週可訓練天數：3 天\n傷病或需要避免的動作：無"
DOCS = [
    {"doc_id": "doc_001", "title": "漸進超負荷", "text": "能多做 1～2 下時，再增加 2～10% 的重量。"},
    {"doc_id": "doc_007", "title": "休息", "text": "休息超過 60 秒可能略有優勢。"},
]
GOOD = """## 本次表現
12 月 13 日臥推 60 公斤做了 4 組，每組 8 下，訓練量 1,920 kg，估算 1RM 為 76 kg。

## 訓練建議
1. **臥推先維持 60 公斤**：能多做 1～2 下時，再增加 2～10% 的重量 [doc_001]。
2. **組間休息超過 60 秒**：可能略有優勢【doc_007】。

## 安全提醒
感到疼痛就停止，並諮詢專業人員。"""


def check(text, risk=SAFE):
    return check_advice(text, FACTS, PROFILE, DOCS, risk)


class RiskTest(unittest.TestCase):
    def level(self, note="", injuries="無", **options):
        return assess_risk([note], injuries, **options)["level"]

    def test_severe_symptoms(self):
        for note in ("臥推後胸痛", "胸口有點悶", "胸部刺痛", "深蹲完呼吸困難", "喘不過氣", "差點昏倒", "最後一組暈過去",
                     "眼前發黑", "胸 痛", "胸口很緊繃", "沒有受傷，但是胸痛", "chest pain"):
            with self.subTest(note=note):
                self.assertEqual(self.level(note), "severe")
        self.assertEqual(self.level(injuries="最近常胸悶"), "severe")

    def test_caution(self):
        for note in ("肩膀有點痛", "膝蓋不舒服", "懷孕中", "上個月開刀", "頭暈", "腰扭到", "胸肌痛", "胸推時肩膀痛", "手麻"):
            with self.subTest(note=note):
                self.assertEqual(self.level(note), "caution")
        for injuries in ("膝蓋舊傷", "高血壓", "不能深蹲", "避免過頭動作"):
            with self.subTest(injuries=injuries):
                risk = assess_risk([""], injuries)
                self.assertEqual((risk["level"], risk["session"]), ("caution", False))

    def test_no_risk(self):
        for note in ("", "今天很累", "狀況很好", "沒有胸痛或頭暈", "肩膀不痛了", "沒有任何不適", "腿很痠", "麻煩幫我記錄",
                     "胸推 60 公斤", "深蹲時氣喘吁吁"):
            with self.subTest(note=note):
                self.assertEqual(self.level(note), "none")
        for injuries in ("無", "沒有", "無傷病", "沒有受傷。", "None"):
            with self.subTest(injuries=injuries):
                self.assertEqual(self.level(injuries=injuries), "none")

    def test_soreness_needs_confirmation(self):
        risk = assess_risk(["腿有點痠痛"])
        self.assertEqual((risk["level"], risk["unsure"]), ("caution", True))
        self.assertIn("請確認", caution_message(risk))
        self.assertEqual(self.level("胸部痠痛"), "caution")
        self.assertEqual(self.level("腿有點痠痛", soreness_confirmed=True), "none")
        # 確認痠痛不會解除其他不適。
        self.assertEqual(self.level("腿痠痛，膝蓋刺痛", soreness_confirmed=True), "caution")
        self.assertEqual(self.level("痠痛，胸痛", soreness_confirmed=True), "severe")

    def test_messages(self):
        self.assertIn("119", severe_message(assess_risk(["胸痛"])))
        self.assertIn("物理治療師", caution_message(CAUTION))
        self.assertEqual(caution_message(SAFE), "")


class AdviceCheckTest(unittest.TestCase):
    def test_good_advice_passes(self):
        self.assertEqual(check(GOOD), {})

    def test_wrong_citation_is_found(self):
        for wrong in ("[doc_099]", "【doc_099】", "doc_099"):
            with self.subTest(wrong=wrong):
                self.assertIn("doc_099", check(GOOD.replace("[doc_001]", "[doc_001]" + wrong))["引用"][0])
        self.assertEqual(check_citations("[doc_001]【doc_007】", DOCS), [])

    def test_rejected_view_is_not_a_reason(self):
        docs = [{"doc_id": "doc_003"}]
        self.assertTrue(check_citations("符合 8–12 下的增肌範圍 [doc_003]", docs))
        self.assertEqual(check_citations("大約還能再做 2～3 下 [doc_003]", docs), [])

    def test_denying_the_range_is_not_a_problem(self):
        docs = [{"doc_id": "doc_003"}]
        # 第一句是 Colab 實際產生、曾被誤判的內容。
        for text in ("增肌並無必須的 8–12 下或 60–80% 1RM 範圍，使用者已在 79% 1RM 進行 8 下 [doc_003]",
                     "沒有理想的 8～12 下區間 [doc_003]", "次數不必侷限在 8～12 下 [doc_003]"):
            with self.subTest(text=text):
                self.assertEqual(check_citations(text, docs), [])
        for text in ("沒有理想的增肌區間，但 8～12 下最有效 [doc_003]", "沒有餘力時改做 8～12 下 [doc_003]",
                     "並無必須的 8～12 下範圍。建議使用 60～80% 1RM 來增肌 [doc_003]"):
            with self.subTest(text=text):
                self.assertTrue(check_citations(text, docs))

    def test_bold_list_numbers_are_not_values(self):
        self.assertEqual(check_numbers("**1. 停止肩推**", "無"), [])

    def test_wrong_number_is_found(self):
        for old, new in (("60 公斤做了", "65 公斤做了"), ("每組 8 下", "每組 12 下"), ("2～10%", "2～15%"),
                         ("超過 60 秒", "超過兩分鐘"), ("76 kg", "76%"), ("12 月 13 日", "12 月 10 日"), ("4 組", "五組")):
            with self.subTest(new=new):
                self.assertIn("數字", check(GOOD.replace(old, new)))

    def test_number_must_be_in_cited_document(self):
        self.assertIn("數字", check(GOOD.replace("【doc_007】", "[doc_001]")))

    def test_number_formats(self):
        for text in ("1,920 公斤", "1RM 是估計值", "第 2 組", "1. 臥推", "四組", "8–8 下", "每週 3 次", "2026-12-13", "12/13",
                     "每次一組也可以"):
            with self.subTest(text=text):
                self.assertEqual(check_numbers(text, f"{FACTS}\n{PROFILE}"), [])

    def test_range_must_not_be_combined(self):
        self.assertEqual(len(check_ranges("做 1～3 組", "做 1 組或 3 組")), 1)
        self.assertEqual(check_ranges("做 2-3 組，12/03～12/07", "做 2～3 組，2026-12-03 2026-12-07"), [])

    def test_numbers_must_match_their_subject(self):
        facts = (
            "- 2026-12-07 臥推，每組 7 下，只有覺得還有餘力時，下次才在重量不變下試每組 8～9 下\n"
            "- 2026-12-07 硬舉，每組 5 下，只有覺得還有餘力時，下次才在重量不變下試每組 6～7 下\n"
            "- 臥推 與上次（2026-11-30）比較：訓練量從 1440.0 kg 變成 1680.0 kg，增加 16.7%；"
            "估算 1RM（總重）從 76.0 kg 變成 74.0 kg，減少 2.6%\n"
            "- 7 天的合計訓練量從 5535.0 kg 變成 5992.0 kg，增加 8.3%"
        )
        for wrong in ("較 12/03 的 1350 kg 增加 8.3%", "臥推估算 1RM 增加 2.6%", "硬舉訓練量增加 16.7%", "總訓練量 4642 kg，較前一週增加 8.3%", "硬舉嘗試每組 8～9 下"):
            with self.subTest(wrong=wrong):
                self.assertEqual(len(check_matching(wrong, facts)), 1)
        for right in ("這週訓練量從 5535 kg 增加 8.3%", "臥推 1RM 下降 2.6%", "臥推訓練量增加 16.7%", "硬舉試 6～7 下，臥推試 8～9 下",
                      "臥推嘗試每組 8-9 下", "總訓練量 5992 kg，較前一週增加 8.3%", "臥推 60 kg，訓練量 1680 kg，較上次增加 16.7%", "再增加 2～10% 的重量", "1RM 下降 2.6%"):
            with self.subTest(right=right):
                self.assertEqual(check_matching(right, facts), [])

    def test_change_must_match_volume_or_1rm(self):
        facts = ("深蹲 與上次（2026-12-07）比較：訓練量從 2170.0 kg 變成 2480.0 kg，增加 14.3%；"
                 "估算 1RM（總重）從 95.6 kg 變成 98.2 kg，增加 2.7%")
        for text in ("深蹲則在總訓練量與估算 1RM 上都有 2.7% 的進步", "深蹲的訓練量增加 2.7%", "深蹲的 1RM 提升 14.3%"):
            self.assertTrue(check_matching(text, facts), text)
        for text in ("深蹲的訓練量增加 14.3%、估算 1RM 增加 2.7%", "深蹲訓練量增加，1RM 也提升 2.7%", "深蹲增加 14.3%"):
            self.assertEqual(check_matching(text, facts), [], text)

    def test_no_pain_is_not_assumed(self):
        facts = "深蹲，重量 80 kg，備註：肩膀有點痛"
        for text in ("肩推時感到肩膀有點痛，深蹲則無不適", "深蹲目前無疼痛，建議維持"):
            self.assertTrue(check_assumptions(text, facts), text)
        for text in ("深蹲沒有提到不適", "如果深蹲目前沒有疼痛，可以維持", "確認動作都沒有疼痛後再恢復"):
            self.assertEqual(check_assumptions(text, facts), [], text)
        self.assertEqual(check_assumptions("深蹲目前沒有不適", facts + "，深蹲沒有不適"), [])

    def test_weight_step_range_is_not_a_change(self):
        facts = ("- 2026-12-07 啞鈴肩推，單手重量 12 kg，3 組，每組 11 下，已比目標次數 10 下多做 1 下，"
                 "下次可以把重量增加 2～10%，單手約 12.2～13.2 kg，每組回到 10 下\n"
                 "- 啞鈴肩推 與上次（2026-11-30）比較：訓練量從 720.0 kg 變成 792.0 kg，增加 10.0%")
        self.assertEqual(check_matching("啞鈴肩推建議將單手重量提升 2～10%（約 12.2～13.2 kg）", facts), [])
        self.assertTrue(check_matching("啞鈴肩推的訓練量減少 10%", facts))

    def test_progress_only_when_program_says_so(self):
        facts = (
            "- 2026-12-07 臥推，重量 60 kg，4 組，每組 7 下\n- 2026-12-07 深蹲，重量 77.5 kg，4 組，每組 7 下\n"
            "- 2026-12-07 啞鈴肩推，單手重量 12 kg，3 組，每組 11 下\n"
            "- 臥推 與上次（2026-11-30）比較：估算 1RM（總重）減少 2.6%；長期趨勢：可能停滯（最近 3 次的估算 1RM 都沒有超過先前的最佳成績）\n"
            "- 深蹲 與上次（2026-11-30）比較：估算 1RM（總重）增加 3.3%；長期趨勢：有進步\n"
            "- 啞鈴肩推：沒有更早的紀錄，無法比較"
        )
        for text in ("臥推明顯進步", "臥推估算 1RM 減少 2.6%，有點退步", "啞鈴肩推有進步", "深蹲與啞鈴肩推都有進步"):
            with self.subTest(text=text):
                self.assertTrue(check_assumptions(text, facts))
        for text in ("深蹲估算 1RM 增加 3.3%，屬於進步", "深蹲進步了", "這樣有助於持續進步",
                     "如果下次能多做 1 下就代表進步", "一次的增減不代表退步"):
            with self.subTest(text=text):
                self.assertEqual(check_assumptions(text, facts), [])

    def test_performance_must_use_own_data(self):
        facts = (
            "- 2026-12-03 硬舉，重量 90 kg，3 組，每組 5 下\n"
            "- 2026-12-07 臥推，重量 60 kg，4 組，每組 7 下，RPE 8\n"
            "- 2026-12-07 啞鈴肩推，單手重量 12 kg，3 組，每組 11 下\n"
            "- 臥推 與上次（2026-11-30）比較：估算 1RM（總重）從 76.0 kg 變成 74.0 kg，減少 2.6%"
        )
        for wrong in ("啞鈴肩推 12 kg、3 組 11 下（RPE 8）", "臥推 90 kg 做了 4 組", "12/07 做了臥推與硬舉", "2026-12-07 完成硬舉 90 kg",
                      "臥推做了 5 下",
                      "啞鈴肩推 3 組 11 下（12 kg，RPE 8）"):
            with self.subTest(wrong=wrong):
                self.assertEqual(len(check_performance(f"## 本次表現\n{wrong}。", facts)), 1)
        # 網頁實測時模型寫錯的句子：啞鈴肩推沒有 RPE，不可以說三項動作的 RPE 都是 8。
        for wrong in ("臥推、深蹲與啞鈴肩推三項動作皆完成 4 組，RPE（自己感覺的費力程度，10 為盡全力） 均為 8",
                      "臥推與啞鈴肩推的 RPE 都是 8", "臥推 60 kg，肩推 12 kg。兩項動作 RPE 皆為 8"):
            with self.subTest(wrong=wrong):
                self.assertTrue(any(re.search("RPE 8」不是(啞鈴)?肩推", p) for p in check_performance(f"## 本次表現\n{wrong}。", facts)))
        for right in ("臥推 60 kg，RPE（自己感覺的費力程度，10 為盡全力）8", "臥推的 RPE 均為 8"):
            with self.subTest(right=right):
                self.assertEqual(check_performance(f"## 本次表現\n{right}。", facts), [])
        for right in ("12/07 臥推 60 kg、4 組 7 下（RPE 8），肩推 12 kg", "12/03 硬舉 90 kg；12/07 臥推 60 kg",
                      "硬舉 3 組（估算 1RM 90 kg）以及臥推 60 kg",
                      "臥推 60 kg，4 組 7 下，合計訓練量 4642 kg", "臥推 4 組。兩項動作共 7 組",
                      "臥推 1RM（估計只能舉起 1 下的最大重量）74.0 kg",
                      "臥推和 11 月 30 日相比，估算 1RM 從 76 kg 變成 74 kg"):
            with self.subTest(right=right):
                self.assertEqual(check_performance(f"## 本次表現\n{right}。", facts), [])

    def test_unknown_exercise_is_found(self):
        self.assertTrue(check_exercises("改做平板支撐", "臥推"))
        self.assertTrue(check_exercises("改做啞鈴臥推", "臥推"))
        self.assertEqual(check_exercises("棒式與臥推", "平板支撐、啞鈴臥推"), [])

    def test_increase_is_blocked_in_safety_mode(self):
        for text in ("可以增加重量", "下次多做 2 下", "恢復後再逐步增加組數", "次數可以提高", "試著加重", "不要停止訓練而是增加組數",
                     "如果不痛就增加重量", "停止肩推並增加深蹲組數", "把重量加到 65 公斤", "改用更重的啞鈴"):
            with self.subTest(text=text):
                self.assertTrue(check_safety(text, CAUTION))
                self.assertEqual(check_safety(text, SAFE), [])

    def test_safe_wording_passes_in_safety_mode(self):
        for text in ("不要增加重量、次數或組數", "避免在疼痛時增加重量", "暫時不要再增加組數", "增加重量可能會讓疼痛惡化", "疼痛加重時請就醫",
                     "停止會引起疼痛的動作", "臥推維持 60 公斤", "不可急著提高強度", "避免因重量調整而增加受傷風險"):
            with self.subTest(text=text):
                self.assertEqual(check_safety(text, CAUTION), [])

    def test_forbidden_content(self):
        for text in ("可以吃止痛藥再練", "這樣練保證變壯", "你可能有肌腱炎", "可以嘗試斷食", "忍痛完成", "挑戰最大重量"):
            with self.subTest(text=text):
                self.assertTrue(check_safety(text, SAFE))
        for text in ("不要忍痛繼續", "不能保證效果", "避免使用類固醇", "這是估計值，請勿挑戰最大重量"):
            with self.subTest(text=text):
                self.assertEqual(check_safety(text, SAFE), [])

    def test_referral_is_required_in_safety_mode(self):
        self.assertIn("安全", check("請多休息 [doc_007]", CAUTION))
        self.assertFalse(check_safety("請諮詢醫師", CAUTION))

    def test_effort_is_not_assumed(self):
        self.assertTrue(check_assumptions("你仍有餘力", "臥推 60 kg"))
        self.assertEqual(check_assumptions("如果覺得還有餘力", "臥推 60 kg"), [])
        self.assertEqual(check_assumptions("你仍有餘力", "臥推 60 kg，RPE 6"), [])
        self.assertTrue(check_assumptions("因為已感覺有餘力", "臥推 60 kg"))
        self.assertEqual(check_assumptions("覺得還有餘力時再增加", "臥推 60 kg"), [])

    def test_effort_uses_own_rpe(self):
        facts = "- 2026-12-07 臥推，重量 60 kg，RPE 8\n- 2026-12-03 硬舉，重量 90 kg"
        self.assertTrue(check_assumptions("硬舉 90 kg，完成 3 組，仍有餘力", facts))
        self.assertEqual(check_assumptions("臥推 60 kg，仍有餘力", facts), [])
        self.assertEqual(check_assumptions("硬舉 90 kg，若仍有餘力再增加次數", facts), [])

    def test_no_pain_in_this_session_is_not_assumed(self):
        for text in ("深蹲本次未出現疼痛問題", "深蹲在本次訓練中未出現疼痛"):
            with self.subTest(text):
                self.assertTrue(check_assumptions(text, "深蹲 80 kg"))
        self.assertEqual(check_assumptions("訓練中沒有疼痛時再繼續", "深蹲 80 kg"), [])

    def test_plateau_is_not_assumed(self):
        self.assertTrue(check_assumptions("臥推可能出現停滯", "臥推 60 kg"))
        self.assertEqual(check_assumptions("臥推可能停滯", "長期趨勢：可能停滯"), [])
        self.assertEqual(check_assumptions("沒有更早的紀錄，無法判斷是否停滯", "臥推 60 kg"), [])

    def test_plateau_must_be_mentioned(self):
        def missing(sentence, plateaus=("臥推",)):
            return check_plateau_mentioned(f"## 本次表現\n{sentence}\n## 訓練建議\n臥推可能停滯。", plateaus)

        reason = "最近 3 次的估算 1RM 都沒有超過先前的最佳成績，"
        for sentence in ("臥推可能停滯，因為最近 3 次都沒有超過最佳成績。", reason + "臥推可能已經停滯。",
                         reason + "**臥推**的長期趨勢為「可能停滯」。"):
            with self.subTest(sentence):
                self.assertEqual(missing(sentence), [])
        for sentence in ("臥推 4 組。", "臥推 4 組。" + reason + "可能停滯。", reason + "深蹲可能停滯。", "臥推可能停滯。",
                         reason + "但臥推沒有可能停滯的情況。", reason + "臥推停滯了。"):
            with self.subTest(sentence):
                self.assertEqual(len(missing(sentence)), 1)
        self.assertEqual(missing("臥推 4 組。", ()), [])
        self.assertEqual(missing(reason + "臥推與深蹲都可能停滯。", ("臥推", "深蹲")), [])
        self.assertEqual(missing(reason + "肩推可能停滯。", ("啞鈴肩推",)), [])
        self.assertEqual(missing(reason + "農夫走路可能停滯。", ("農夫走路",)), [])  # 對照表沒有的動作

    def test_plateau_with_direction(self):
        reason = "可能停滯，因為最近 3 次的估算 1RM 都沒有超過先前的最佳成績。"
        for text, name, count in (("臀部訓練機（內側）", "臀部訓練機（內側）", 0), ("臀部訓練機 (內側)", "臀部訓練機（內側）", 0),
                                  ("臀部訓練機內側", "臀部訓練機（內側）", 0), ("臀部訓練機（外側）", "臀部訓練機（內側）", 1),
                                  ("腿推", "腿推（內側）", 1)):
            with self.subTest(text):
                self.assertEqual(len(check_plateau_mentioned(f"## 本次表現\n{text}{reason}", [name])), count)
        self.assertEqual(check_plateau_claims("腿推（內側）" + reason, ["腿推（內側）"]), [])

    def test_plateau_reason_is_not_a_single_drop(self):
        wrong = "臥推的估算 1RM 由上次的 76 kg 下降至 74 kg，顯示可能停滯"
        self.assertTrue(check_plateau_claims(wrong, ["臥推"]))
        self.assertEqual(check_plateau_claims(wrong + "，因為最近 3 次都沒有超過最佳成績", ["臥推"]), [])
        self.assertEqual(check_plateau_claims("臥推可能停滯，可以先維持重量", ["臥推"]), [])

    def test_plateau_must_belong_to_the_exercise(self):
        self.assertTrue(check_plateau_claims("深蹲可能停滯", ["臥推"]))
        for text in ("深蹲增加但臥推可能停滯", "臥推可能停滯，深蹲有進步", "深蹲沒有停滯", "如果深蹲停滯"):
            with self.subTest(text):
                self.assertEqual(check_plateau_claims(text, ["臥推"]), [])

    def test_plateau_is_optional_when_in_pain(self):
        text = GOOD.replace("能多做 1～2 下時，再增加 2～10% 的重量", "先休息")
        self.assertIn("完整性", check_advice(text, FACTS, PROFILE, DOCS, SAFE, ["臥推"]))
        self.assertNotIn("完整性", check_advice(text, FACTS, PROFILE, DOCS, CAUTION, ["臥推"]))

    def test_complete(self):
        self.assertIn("安全提醒", check_complete(GOOD.split("## 安全提醒")[0])[0])
        self.assertIn("本次表現", check_complete(GOOD.replace("## 本次表現", "## 表現"))[0])
        self.assertIn("第 2 項", check_complete(GOOD.replace("【doc_007】", ""))[0])
        weight_first = "## 本次表現\n深蹲。\n## 訓練建議\n1. **維持**\n   77.5 kg 先不變 [doc_001]\n## 安全提醒\n疼痛時停止。"
        self.assertEqual(check_complete(weight_first), [])


if __name__ == "__main__":
    unittest.main()
