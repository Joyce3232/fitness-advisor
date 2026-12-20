"""Gradio 介面：輸入文字 → 解析 → 確認表格 → 計算結果 → 儲存與趨勢 → 訓練建議 → 匯出報告。

執行方式：python app.py
臨時公開：python app.py --share（需先在 .env 設定帳號密碼）
這個檔案只處理畫面與流程，公式在 src/calculator.py，prompt 在 prompts/。
"""

import os
import sys
import tempfile
from datetime import date
from pathlib import Path

import gradio as gr
from dotenv import load_dotenv

from src.advisor import (
    EQUIPMENT, EXPERIENCES, GOALS, AdvisorError, advise, describe_checks, format_references, full_width_tilde, missing_profile,
)
from src.chat import MAX_QUESTION, ChatError, answer, format_answer
from src.analysis import PLATEAU_RULE, exercise_history, week_comparison
from src.checks import assess_risk, severe_message
from src.importer import FILE_TYPES, MAX_CHARS, MAX_FILE_MB, ImportFileError, read_record
from src.llm import ROOT, LLMError
from src.parser import ParseError, parse_text
from src.report import DISCLAIMER, SINGLE, WEEK, build_report, report_entries, trend_chart
from src.report_docx import build_docx
from src.retriever import RetrieverError
from src.storage import (
    PRIVATE_LOG, SAMPLE_LOG, TRIAL_LOG, StorageError, add_entries, load_log, log_version, replace_log,
)
from src.style import CSS, LOAD_THEME_JS, THEME, TOGGLE_THEME_JS
from src.table import (
    HEADERS, OVERVIEW_HEADERS, RESULT_HEADERS, SUMMARY_HEADERS,
    entries_to_rows, overview_rows, result_rows, rows_to_entries, summary_rows,
)

# 虛構的示範資料
EXAMPLES = [
    "今天臥推 60 公斤 4 組 8 下，啞鈴肩推單手 12 公斤 3 組 10 下",
    "昨天深蹲單邊 20 公斤，槓 20 公斤，5 組 5 下，RPE 8",
    "硬舉 100 公斤 5 下、5 下、3 下，引體向上 3 組 8 下",
]

TABLE_HELP = """
- **單位**：`kg` 或 `lb`
- **重量計算方式**：`總重`（含槓或器械重量）、`單手`（每手的重量）、`單邊`（槓鈴一邊的槓片，需填槓重）、`徒手`
- **RPE**：自己感覺的費力程度，1 最輕鬆、10 已盡全力，不確定可以留空
- **空白**：原文沒有提到
"""

RESULT_HELP = """
- **訓練量**：這次總共舉起的重量，等於每次總負荷 × 次數 × 組數。
- **1RM**：估計只能舉起 1 下的最大重量，以 Epley 公式計算，超過 12 下不估算。這是估計值，請不要直接用來挑戰最大重量。
"""

# 還沒有資料時顯示的提示
UPLOAD_HINT = "也可以上傳 .docx 或 .txt，內容會先放進上方的輸入框，按「解析」後才會傳送。"
PARSE_HINT = "按下「解析」後，會在這裡顯示表格，讓你核對和修改。"
RESULT_HINT = "按下「確認並計算」後，會在這裡顯示訓練量與估算 1RM。"
ADVICE_HINT = "按下「產生訓練建議」後，會在這裡顯示建議與參考依據。"
REPORT_HINT = "按下「產生報告」後，會在這裡提供下載檔案。"
PUBLIC_HINT = "這裡只能使用示範資料，不能儲存紀錄。"
TRIAL_HINT = "⚠️ 「共用試用紀錄」會存在主持人的電腦，所有拿到網址的人都能看到、修改和刪除。請只輸入虛構資料。"
CHAT_HINT = "可以問訓練觀念或這次的建議，例如「RPE 是什麼？」。回答只根據知識庫，並附上參考來源。"

CHAT_HELP = """
- 每個問題分開回答，顧問不會記得前面的對話，請把問題寫完整。
- 已經在「建議與報告」產生建議時，可以問「為什麼這樣建議」，顧問會參考那份建議。
- 回答會經過引用、數字與安全檢查；知識庫沒有資料時，會直接說明。
- 問題會傳送到 Groq，請勿輸入姓名、電話等個人資料。
"""
CHAT_SAFETY = "**⚠️ 安全提醒**：提到疼痛或不適時，顧問只會提醒你停止並諮詢醫師或物理治療師，不會判斷傷勢。"
CHAT_EXAMPLES = ["RPE 是什麼？", "什麼時候可以增加重量？", "為什麼這次的建議不加重？"]

MY_LOG, SAMPLE, TRIAL = "我的紀錄", "示範資料（虛構）", "共用試用紀錄"

# 報告含有個人資料，只放在暫存資料夾，關閉程式時自動刪除。
REPORT_FOLDER = tempfile.TemporaryDirectory(prefix="fitness-report-", ignore_cleanup_errors=True)


# run_history 會把輸入內容存在瀏覽器，關閉後才不會在別人的電腦留下訓練紀錄。
LAUNCH_OPTIONS = {"theme": THEME, "css": CSS, "js": LOAD_THEME_JS, "run_history": False, "footer_links": [],
                  "max_file_size": f"{MAX_FILE_MB}mb"}


MIN_PASSWORD_LENGTH = 8


def share_auth():
    """讀取公開網址的帳號密碼。沒有設定時不允許公開，避免額度被別人使用。"""
    load_dotenv(ROOT / ".env", encoding="utf-8-sig")
    username = os.environ.get("SHARE_USERNAME", "").strip()
    password = os.environ.get("SHARE_PASSWORD", "").strip()
    if not username or not password:
        raise ValueError("請先在 .env 填入 SHARE_USERNAME 和 SHARE_PASSWORD，才能開啟公開網址。")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"SHARE_PASSWORD 太短，至少需要 {MIN_PASSWORD_LENGTH} 個字元。")
    return username, password


def launch_options(share):
    """share 一律明確指定，避免環境變數 GRADIO_SHARE 在沒有密碼時公開介面。"""
    if not share:
        return {**LAUNCH_OPTIONS, "share": False}
    return {
        **LAUNCH_OPTIONS, "share": True, "auth": share_auth(),
        "auth_message": "請輸入帳號密碼。試用時請使用虛構資料，不要輸入個人資料。",
    }


def bullet_list(title, messages):
    return f"**{title}**\n\n" + "\n".join(f"- {message}" for message in messages)


def severe_warning(texts):
    """有胸痛等嚴重症狀時，不必等到產生建議，立即提醒就醫。"""
    risk = assess_risk(texts)
    return severe_message(risk) + "\n\n" if risk["level"] == "severe" else ""


def on_upload(path, text):
    """讀取上傳的檔案並放進輸入框，還不會送出。回傳 (輸入框內容, 說明)。無法讀取時保留原本的內容。"""
    if not path:
        return text, ""
    try:
        content = read_record(path)
    except ImportFileError as error:
        return text, f"⚠️ {error}"
    finally:
        Path(path).unlink(missing_ok=True)  # 這是暫存的副本，不影響使用者原本的檔案
    replaced = "原本輸入的內容已被取代。" if text and text.strip() else ""
    return content, f"已讀取 {len(content)} 個字。{replaced}請先確認內容，刪除姓名等個人資料，再按「解析」。"


def on_parse(text):
    """解析文字並填入表格，同時清除前一次的計算結果。"""
    cleared = ("", [], [], "")
    warning = severe_warning([text])
    used = []
    try:
        entries, issues = parse_text(text, used=used)
    except (ParseError, LLMError) as error:
        return ([], f"{warning}⚠️ {error}", *cleared)
    if not entries:
        return ([], f"{warning}⚠️ 沒有找到訓練內容，請換個說法再試一次。", *cleared)

    # 沒有提到日期時帶入今天；無法判斷的日期留空，由使用者填寫。
    unknown_dates = {issue["index"] for issue in issues if issue["field"] == "date"}
    filled = []
    for index, entry in enumerate(entries):
        if entry["date"] is None and index not in unknown_dates:
            entry["date"] = date.today().isoformat()
            filled.append(f"第 {index + 1} 列：沒有提到日期，先填入今天")

    # 沒有寫單位時先填入公斤。紀錄中出現磅時可能混用兩種單位，因此留空由使用者填寫。
    if not any(word in text.lower() for word in ("lb", "磅", "pound")):
        rows = [index for index, entry in enumerate(entries) if entry["weight"] is not None and entry["unit"] is None]
        for index in rows:
            entries[index]["unit"] = "kg"
        issues = [issue for issue in issues if not (issue["field"] == "unit" and issue["index"] in rows)]
        if rows:
            filled.append(f"第 {'、'.join(str(index + 1) for index in rows)} 列：沒有寫單位，先填入 kg，如果不是公斤請修改")

    messages = [
        issue["message"] if issue["index"] is None else f"第 {issue['index'] + 1} 列：{issue['message']}"
        for issue in issues
    ] + filled
    status = f"解析出 {len(entries)} 筆資料。"
    if used:
        status += f"（使用模型：{used[-1]}）"
    if messages:
        status += "\n\n" + bullet_list("請確認以下項目", messages)
    return (entries_to_rows(entries), warning + status, *cleared)


def on_calculate(rows):
    """檢查使用者確認後的表格，通過後才計算。"""
    entries, errors, missing = rows_to_entries(rows, date.today())
    if errors:
        return bullet_list("⚠️ 請先修正以下問題，再重新計算", errors), [], [], ""
    if not entries:
        return "⚠️ 表格沒有資料，請先解析或自行填寫。", [], [], ""
    status = "計算完成。"
    if missing:
        status += "\n\n" + bullet_list("以下資料沒有填寫，相關結果會顯示為「—」", missing)
    warning = severe_warning([entry["note"] for entry in entries])
    return warning + status, result_rows(entries), summary_rows(entries), ""


def on_edit():
    """表格修改後，舊的結果已不符合，因此清除。"""
    return "表格已修改，請按「確認並計算」。", [], [], ""


def log_path(source, allow_private):
    """決定讀取哪一份紀錄。沒有 allow_private 時，不論畫面傳來什麼選項，都不會使用個人紀錄。"""
    if source == TRIAL:
        return TRIAL_LOG
    return PRIVATE_LOG if allow_private and source == MY_LOG else SAMPLE_LOG


def on_save(rows, source, allow_private):
    """儲存確認過的紀錄。只能存到自己的紀錄或共用試用紀錄，不會改動示範資料。"""
    path = log_path(source, allow_private)
    if path == SAMPLE_LOG:
        return f"⚠️ 目前使用虛構的示範資料，不能儲存。請先在上方改選「{MY_LOG if allow_private else TRIAL}」。"
    entries, errors, _ = rows_to_entries(rows, date.today())
    if errors:
        return bullet_list("⚠️ 請先修正以下問題，再儲存", errors)
    if not entries:
        return "⚠️ 沒有資料可以儲存，請先解析或自行填寫。"
    try:
        added, skipped = add_entries(path, entries)
    except StorageError as error:
        return f"⚠️ {error}"
    status = f"✅ 已儲存 {added} 筆紀錄。" if added else "沒有新增紀錄。"
    if skipped:
        status += f"有 {skipped} 筆和已儲存的內容完全相同，沒有重複加入。"
    return status + "\n\n如果是更正之前存過的紀錄，請到「歷史與趨勢」的「修改或刪除歷史紀錄」刪除舊的那一筆，避免重複計算。"


def on_load_history(source, exercise, allow_private):
    """載入歷史紀錄，更新摘要、動作選單、趨勢圖與可修改的表格。"""
    path = log_path(source, allow_private)
    try:
        version = log_version(path)
        entries = load_log(path)
    except StorageError as error:
        return f"⚠️ {error}", [], gr.Dropdown(choices=[], value=None), None, [], None
    if not entries:
        return "還沒有儲存的紀錄。在「記錄訓練」儲存第一筆後，這裡會顯示摘要與趨勢圖。", [], gr.Dropdown(choices=[], value=None), None, [], version
    exercises = list(exercise_history(entries))
    exercise = exercise if exercise in exercises else exercises[0]
    return (
        f"共有 {len(entries)} 筆紀錄。", overview_rows(entries), gr.Dropdown(choices=exercises, value=exercise),
        trend_chart(entries, exercise), entries_to_rows(entries), version,
    )


def on_select_exercise(source, exercise, allow_private):
    try:
        return trend_chart(load_log(log_path(source, allow_private)), exercise)
    except StorageError:
        return None


def on_edit_history(rows, source, version, allow_private):
    """儲存修改後的歷史紀錄；整列清空代表刪除。回傳 (是否成功, 說明)。"""
    path = log_path(source, allow_private)
    if path == SAMPLE_LOG:
        return False, "⚠️ 虛構的示範資料不能修改。"
    entries, errors, _ = rows_to_entries(rows, date.today())
    if errors:
        return False, bullet_list("⚠️ 請先修正以下問題，再儲存", errors)
    try:
        replace_log(path, entries, version)
    except StorageError as error:
        return False, f"⚠️ {error}"
    return True, f"✅ 已儲存修改，目前共有 {len(entries)} 筆紀錄。修改前的內容備份在 {path.name}.bak。"


TARGET_ERROR = "⚠️ 每組目標次數請填 1～100 的整數，例如 16；不需要時請留空。"


def parse_target(value):
    """每組目標次數可以不填。回傳整數或 None；格式不對時回傳 False，由呼叫的函式提示使用者。"""
    text = str(value or "").strip()
    if not text:
        return None
    return int(text) if text.isdigit() and 1 <= int(text) <= 100 else False


def make_profile(goal, experience, days, equipment, injuries, target_reps=None):
    return {
        "goal": goal, "experience": experience, "days_per_week": days,
        "equipment": equipment, "injuries": (injuries or "").strip(), "target_reps": parse_target(target_reps) or None,
    }


def report_dates(source, allow_private):
    """已儲存的訓練日期，由新到舊。"""
    try:
        return sorted({entry["date"] for entry in load_log(log_path(source, allow_private))}, reverse=True)
    except StorageError:
        return []


NO_RANGE = "⚠️ 請先儲存訓練紀錄，再選擇範圍與日期。"
NO_ENTRIES = "⚠️ 這段期間沒有紀錄，請重新選擇日期。"


def advise_saved(history, profile, text, soreness_confirmed, scope, end, progress):
    """以已儲存的紀錄產生建議：所選範圍是「本次」，其餘紀錄用來比較與判斷趨勢。"""
    return advise(
        profile, report_entries(history, end, scope), progress=lambda message: progress(None, desc=message),
        raw_text=text or "", soreness_confirmed=soreness_confirmed, history=history,
        summary_lines=week_comparison(history, end) if scope == WEEK else (),
    )


def on_report(text, goal, experience, days, equipment, injuries, soreness_confirmed, scope, end,
              source=SAMPLE, allow_private=False, target_reps=None, progress=gr.Progress()):
    """產生 HTML 與 Word 報告。回傳 (說明, [HTML 路徑, Word 路徑])，沒有產生時為 None。"""
    if not end or scope not in (SINGLE, WEEK):
        return NO_RANGE, None
    if parse_target(target_reps) is False:
        return TARGET_ERROR, None
    profile = make_profile(goal, experience, days, equipment, injuries, target_reps)
    path = log_path(source, allow_private)
    result, error = None, ""
    try:
        history = load_log(path)
        if not report_entries(history, end, scope):
            return NO_ENTRIES, None
        result = advise_saved(history, profile, text, soreness_confirmed, scope, end, progress)
    except StorageError as problem:
        return f"⚠️ {problem}", None
    except (AdvisorError, LLMError, RetrieverError) as problem:
        if missing_profile(profile):
            return f"⚠️ {problem}", None
        error = str(problem)  # 無法產生建議時，仍然匯出紀錄與圖表
    progress(None, desc="正在整理報告…")
    report = (history, end, scope, profile, result, error)
    sample = path == SAMPLE_LOG
    stem = Path(tempfile.mkdtemp(dir=REPORT_FOLDER.name)) / f"健身報告_{end}_{scope}"
    html, word = stem.with_suffix(".html"), stem.with_suffix(".docx")
    html.write_text(build_report(*report, sample=sample), encoding="utf-8")
    word.write_bytes(build_docx(*report, sample=sample))
    files = [str(html), str(word)]
    if error:
        return f"⚠️ 報告已產生，但沒有訓練建議：{error}", files
    if not result["text"]:
        return "⚠️ 報告已產生，但因為安全考量，沒有包含訓練建議。請先閱讀報告中的提醒。", files
    if result["problems"]:
        return "⚠️ 報告已產生，但部分建議重寫後仍沒有通過檢查。問題列在報告中，建議重新產生一次。", files
    return ("✅ 報告已產生，有 HTML 與 Word 兩種格式。HTML 用瀏覽器開啟，按 Ctrl+P（Mac 為 Command+P）可以另存成 PDF；"
            "Word 檔可以直接修改。"), files


def on_advise(text, goal, experience, days, equipment, injuries, soreness_confirmed, scope, end,
              source=SAMPLE, allow_private=False, target_reps=None, progress=gr.Progress()):
    """依已儲存的紀錄與個人設定產生建議。text 是「記錄訓練」的原始輸入，只用來判斷是否有不適。"""
    if not end or scope not in (SINGLE, WEEK):
        return NO_RANGE
    if parse_target(target_reps) is False:
        return TARGET_ERROR
    profile = make_profile(goal, experience, days, equipment, injuries, target_reps)
    path = log_path(source, allow_private)
    try:
        history = load_log(path)
        if not report_entries(history, end, scope):
            return NO_ENTRIES
        result = advise_saved(history, profile, text, soreness_confirmed, scope, end, progress)
    except (AdvisorError, LLMError, RetrieverError, StorageError) as error:
        return f"⚠️ {error}"
    period = f"到 {end} 為止的 7 天" if scope == WEEK else f"{end} 當天"
    note = f"> 依據：{period}的紀錄，並與之前所有已儲存的紀錄比較。"
    if path == SAMPLE_LOG:
        note += "這些是**虛構的示範資料**，不是你自己的紀錄。"
    elif path == TRIAL_LOG:
        note += "這些是**共用試用紀錄**，可能包含其他人輸入的內容。"
    return note + "\n\n" + format_advice(result)


def format_advice(result):
    """將建議、檢查結果與參考依據排成畫面內容。"""
    if result["blocked"]:
        return f"{result['blocked']}\n\n{DISCLAIMER}"
    parts = [result["notice"]] if result["notice"] else []
    if result["comparison"]:
        parts.append("## 與過去比較\n" + "\n".join(f"- {line}" for line in result["comparison"]))
    if result["text"]:
        parts.append(result["text"])
        if result["goal_note"]:
            parts.append(f"> {result['goal_note']}")
        parts.append("## 參考依據\n" + (format_references(result["references"]) or "這次的建議沒有引用知識庫文件。"))
    parts.append(describe_checks(result))
    parts.append(f"（使用模型：{'、'.join(dict.fromkeys(result['used']))}）\n\n{DISCLAIMER}")
    return "\n\n".join(parts)


def add_question(question, messages):
    """先把問題顯示在對話中，回傳 (對話紀錄, 清空的輸入框, 要回答的問題)。"""
    messages = list(messages or [])
    question = full_width_tilde((question or "").strip())
    if not question:
        return messages, "", ""
    return messages + [{"role": "user", "content": question}], "", question


def on_ask(question, messages, advice):
    """回答「問健身顧問」的問題，回傳加上回答的對話紀錄。"""
    messages = list(messages or [])
    if not question:
        return messages
    # 只有真正產生過的建議才提供給模型，提示文字不算。
    advice = advice if advice and "## 訓練建議" in advice else ""
    try:
        reply = format_answer(answer(question, advice))
    except (ChatError, LLMError, RetrieverError) as problem:
        reply = f"⚠️ {problem}"
    return messages + [{"role": "assistant", "content": reply}]


def card(title):
    """每個步驟都用相同樣式的卡片。"""
    column = gr.Column(elem_classes="card")
    with column:
        gr.Markdown(f"## {title}")
    return column


def help_text(title, content):
    """說明文字統一放在可以展開的區塊。"""
    with gr.Accordion(title, open=False, elem_classes="help"):
        gr.Markdown(content)


def action_button(label, **options):
    return gr.Button(label, variant="primary", elem_classes="action", **options)


def build_app(allow_private=False, allow_trial=False):
    """allow_private 為 True 時才能讀寫個人紀錄，只能在沒有公開網址時使用。

    allow_trial 為 True 時提供訪客共用的試用紀錄，用於公開網址，不能和 allow_private 同時開啟。
    兩者都是 False 時（例如 Colab）只能使用示範資料。
    """
    if allow_private and allow_trial:
        raise ValueError("公開網址不能使用個人紀錄。")
    can_save = allow_private or allow_trial
    sources = [MY_LOG, SAMPLE] if allow_private else [TRIAL, SAMPLE] if allow_trial else [SAMPLE]
    source_hint = ("「我的紀錄」只存在這台電腦。截圖或展示時，請改用示範資料。" if allow_private
                   else TRIAL_HINT if allow_trial else PUBLIC_HINT)
    # 關閉使用統計，避免額外傳送資料。
    with gr.Blocks(title="健身阻力訓練 AI 顧問", analytics_enabled=False, delete_cache=(3600, 3600), fill_width=True) as demo:
        # 資料來源會影響儲存、趨勢、建議與報告，因此放在所有分頁的上方。
        with gr.Row(elem_classes="topbar"):
            gr.Markdown("# 健身阻力訓練 AI 顧問\n用平常的說法輸入訓練內容，確認後計算訓練量與估算 1RM，並取得有依據的訓練建議。",
                        elem_classes="header")
            source = gr.Radio(
                sources, value=sources[0], label="資料來源", info=source_hint, elem_classes="source",
            )
            theme_button = gr.Button("切換深色", elem_id="theme-button", elem_classes="theme-button")
            theme_button.click(None, js=TOGGLE_THEME_JS)

        with gr.Tab("記錄訓練"):
            with gr.Row(elem_classes="split"):
                with card("1. 輸入訓練紀錄"):
                    text = gr.Textbox(
                        label="訓練紀錄", lines=4, max_lines=14, max_length=MAX_CHARS,
                        placeholder="例如：今天臥推 60 公斤 4 組 8 下",
                        info="內容會傳送到 Groq 解析，請勿輸入姓名、電話等個人資料。",
                    )
                    upload_status = gr.Markdown(UPLOAD_HINT, elem_classes="hint")
                    with gr.Row(elem_classes="actions"):
                        upload_button = gr.UploadButton("上傳檔案", file_types=FILE_TYPES, elem_classes="action")
                        parse_button = action_button("解析")
                    gr.Examples(EXAMPLES, inputs=text, label="範例（虛構資料）")
                with gr.Column(elem_classes="stack"):
                    with card("2. 確認資料"):
                        parse_status = gr.Markdown(PARSE_HINT)
                        with gr.Column(visible=False) as table_area:
                            table = gr.Dataframe(
                                headers=HEADERS, datatype="str", type="pandas", interactive=True, column_count=len(HEADERS),
                                show_row_numbers=True, label="訓練資料（點兩下儲存格可以修改）", wrap=True,
                            )
                            help_text("欄位說明", TABLE_HELP)
                            calculate_button = action_button("確認並計算")
                    with card("3. 計算結果"):
                        calculate_status = gr.Markdown(RESULT_HINT)
                        with gr.Column(visible=False) as result_area:
                            summary = gr.Dataframe(headers=SUMMARY_HEADERS, interactive=False, label="各動作總計", wrap=True)
                            details = gr.Dataframe(
                                headers=RESULT_HEADERS, interactive=False, show_row_numbers=True, label="每筆資料", wrap=True,
                            )
                            help_text("名詞說明：訓練量與 1RM", RESULT_HELP)
                            save_button = action_button("儲存這次紀錄", interactive=can_save)
                            save_status = gr.Markdown("" if can_save else PUBLIC_HINT)

        with gr.Tab("歷史與趨勢"):
            with card("歷史摘要與趨勢圖"):
                history_status = gr.Markdown()
                with gr.Column(visible=False) as history_area, gr.Row(elem_classes="split even"):
                    with gr.Column():
                        history_overview = gr.Dataframe(
                            headers=OVERVIEW_HEADERS, interactive=False, label="各動作摘要", wrap=True)
                        help_text("「可能停滯」的判斷方式", PLATEAU_RULE)
                    with gr.Column():
                        exercise = gr.Dropdown([], label="選擇動作", interactive=True)
                        chart = gr.Plot(label="趨勢圖", show_label=False, elem_classes="chart")
            with gr.Column(visible=can_save), card("修改或刪除歷史紀錄"):
                with gr.Accordion("展開表格", open=False, elem_classes="help"):
                    gr.Markdown("點兩下儲存格可以修改。要刪除時，在該列按右鍵選「刪除列」。完成後按「儲存修改」。")
                    history_table = gr.Dataframe(
                        headers=HEADERS, datatype="str", type="pandas", interactive=True, column_count=len(HEADERS),
                        show_row_numbers=True, label="歷史紀錄", wrap=True,
                    )
                    with gr.Row(elem_classes="actions"):
                        reload_button = gr.Button("重新載入", elem_classes="action")
                        edit_button = action_button("儲存修改")
                    edit_status = gr.Markdown()

        with gr.Tab("建議與報告"):
            with gr.Row(elem_classes="split"):
                with card("1. 個人設定"):
                    gr.Markdown("除了「每組目標次數」，以下欄位都要填寫，建議才會符合你的情況。這些設定不會儲存。")
                    goal = gr.Radio(GOALS, value=None, label="訓練目標")
                    days = gr.Radio(list(range(1, 8)), value=None, label="每週可訓練天數")
                    experience = gr.Radio(
                        EXPERIENCES, value=None, label="訓練經驗",
                        info="新手：剛開始或規律訓練不到半年；中階：規律訓練半年以上；進階：規律訓練多年",
                    )
                    equipment = gr.CheckboxGroup(EQUIPMENT, value=[], label="可使用的器材（可複選）")
                    injuries = gr.Textbox(
                        label="傷病或需要避免的動作", max_length=200, placeholder="例如：右膝舊傷，不能深蹲。沒有請填「無」",
                        info="內容會傳送到 Groq，請只寫必要的資訊。",
                    )
                    target = gr.Textbox(
                        label="每組目標次數（可不填）", max_length=3, placeholder="例如 16",
                        info="例如平常都做 16 下就填 16。比目標多做 1 下以上時，「下次訓練怎麼做」會改成增加 2～10% 的重量。",
                    )
                    soreness = gr.Checkbox(
                        value=False, label="我確認提到的痠痛或緊繃只是一般肌肉痠痛",
                        info="只有寫到痠痛、緊繃時才需要確認。關節疼痛、刺痛或不確定時，請不要勾選。",
                    )
                with gr.Column(elem_classes="stack"):
                    with card("2. 訓練建議"):
                        gr.Markdown(
                            "依已儲存的紀錄產生：所選範圍是「本次」，並與之前所有紀錄比較進步與停滯。"
                            "建議由 AI 撰寫，並由程式檢查引用、數字與安全，但仍可能有錯。身體有不適時，請先諮詢專業人員。"
                        )
                        with gr.Row():
                            scope = gr.Radio([SINGLE, WEEK], value=SINGLE, label="範圍", info="一週：到所選日期為止，共 7 天")
                            end = gr.Dropdown([], label="訓練日期", info="只會列出已儲存的日期", interactive=True)
                        advise_button = action_button("產生訓練建議")
                        advice = gr.Markdown(ADVICE_HINT, min_height=80, elem_classes="advice")
                    with card("3. 匯出健身報告"):
                        gr.Markdown("使用上方選擇的範圍與日期，重新產生建議並整理成一份報告。報告包含傷病等資料，分享前請先確認內容。")
                        report_button = action_button("產生報告")
                        report_status = gr.Markdown(REPORT_HINT, min_height=60)
                        report_file = gr.File(label="健身報告（HTML 與 Word）", file_count="multiple", interactive=False, visible=False)

        gr.Markdown(DISCLAIMER, elem_classes="footnote")

        # 「問健身顧問」放在右側可以收合的側欄，三個分頁都能使用。
        with gr.Sidebar(label="問健身顧問", open=False, position="right", width=380, elem_classes="chat"):
            gr.Markdown("## 問健身顧問")
            gr.Markdown(CHAT_SAFETY)
            help_text("使用說明", CHAT_HELP)
            chatbot = gr.Chatbot(height=420, feedback_options=None, placeholder=CHAT_HINT, label="對話",
                                 allow_tags=False)
            question = gr.Textbox(label="你的問題", lines=1, max_length=MAX_QUESTION, placeholder="例如：RPE 是什麼？",
                                  info="按 Enter 或「送出」。第一次回答約需 30 秒載入向量模型。")
            with gr.Row(elem_classes="actions"):
                ask_button = action_button("送出")
                clear_button = gr.Button("清除對話", elem_classes="action")
            gr.Examples(CHAT_EXAMPLES, inputs=question, label="範例問題")
            gr.Markdown(DISCLAIMER, elem_classes="footnote")
        pending = gr.State("")
        for trigger in (ask_button.click, question.submit):
            trigger(add_question, [question, chatbot], [chatbot, question, pending]).then(
                on_ask, [pending, chatbot, advice], chatbot)
        clear_button.click(lambda: ([], ""), None, [chatbot, question])

        version = gr.State()
        history = [history_status, history_overview, exercise, chart, history_table, version,
                   end, report_status, report_file, advice, history_area]

        def no_report():
            return REPORT_HINT, gr.File(value=None, visible=False)

        def load_history(source, exercise):
            dates = report_dates(source, allow_private)
            loaded = on_load_history(source, exercise, allow_private)
            return (*loaded, gr.Dropdown(choices=dates, value=dates[0] if dates else None), *no_report(),
                    ADVICE_HINT, gr.Column(visible=bool(loaded[1])))

        # 使用 allow_private 的函式都包在這裡，讓使用者無法從畫面改變權限。
        demo.load(load_history, [source, exercise], history)
        source.change(load_history, [source, exercise], history)
        reload_button.click(load_history, [source, exercise], history)
        exercise.input(lambda source, name: on_select_exercise(source, name, allow_private), [source, exercise], chart)
        save_button.click(lambda rows, source: on_save(rows, source, allow_private), [table, source], save_status).then(
            load_history, [source, exercise], history)

        def edit_history(rows, source, version, exercise):
            # 沒有儲存成功時不重新載入，保留使用者正在修改的內容。
            saved, message = on_edit_history(rows, source, version, allow_private)
            return (message, *(load_history(source, exercise) if saved else [gr.skip()] * len(history)))

        edit_button.click(edit_history, [history_table, source, version, exercise], [edit_status, *history])

        def start_advise(text, goal, experience, days, equipment, injuries, soreness, scope, end, source, target,
                         progress=gr.Progress()):
            return on_advise(text, goal, experience, days, equipment, injuries, soreness, scope, end,
                             source, allow_private, target, progress)

        def start_report(text, goal, experience, days, equipment, injuries, soreness, scope, end, source, target,
                         progress=gr.Progress()):
            status, file = on_report(text, goal, experience, days, equipment, injuries, soreness, scope, end,
                                     source, allow_private, target, progress)
            return status, gr.File(value=file, visible=bool(file))

        def show_results(values):
            """沒有計算結果時顯示提示，並隱藏空白的表格。"""
            status, details, summary, advice = values
            return status or RESULT_HINT, details, summary, advice or ADVICE_HINT, gr.Column(visible=bool(details))

        def parse(text):
            # 解析失敗時也顯示表格，讓使用者可以自行填寫。
            rows, status, *values = on_parse(text)
            return rows, status, gr.Column(visible=True), *show_results(values)

        # 資料或設定改變後，舊的建議已不符合，因此一併清除並停止正在產生的建議。
        profile = [goal, experience, days, equipment, injuries, soreness]
        advising = advise_button.click(start_advise, [text, *profile, scope, end, source, target], advice)
        results = [calculate_status, details, summary, advice, result_area]
        upload_button.upload(on_upload, [upload_button, text], [text, upload_status])
        parse_button.click(parse, text, [table, parse_status, table_area, *results], cancels=[advising])
        calculate_button.click(lambda rows: show_results(on_calculate(rows)), table, results, cancels=[advising])
        table.input(lambda: show_results(on_edit()), None, results, cancels=[advising])
        if can_save:
            for button in (parse_button, calculate_button):
                button.click(lambda: "", None, save_status)
        for component in [*profile, target, source, scope, end]:
            component.input(lambda: ADVICE_HINT, None, advice, cancels=[advising])
        reporting = report_button.click(
            start_report, [text, *profile, scope, end, source, target], [report_status, report_file])
        for component in [*profile, target, source, scope, end]:
            component.input(no_report, None, [report_status, report_file], cancels=[reporting])
    return demo


if __name__ == "__main__":
    share = "--share" in sys.argv[1:]
    try:
        options = launch_options(share)
    except ValueError as error:
        sys.exit(f"[失敗] {error}")
    build_app(allow_private=not share, allow_trial=share).launch(inbrowser=True, **options)
