"""統一的模型呼叫。預設使用 120b，額度不足時自動改用 20b。

金鑰從專案根目錄的 .env 載入，不會出現在錯誤訊息中。"""

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

DEV_MODEL = "groq:openai/gpt-oss-20b"
DEMO_MODEL = "groq:openai/gpt-oss-120b"


class LLMError(Exception):
    """模型呼叫失敗。訊息可以直接顯示給使用者。"""


class LLMFormatError(LLMError):
    """模型產生的內容不是正確的 JSON，可以重做。"""


class LLMQuotaError(LLMError):
    """已達到使用額度，可以改用另一個模型。"""


@lru_cache(maxsize=None)
def _get_client(max_retries=2):
    load_dotenv(ROOT / ".env", encoding="utf-8-sig")
    if not os.environ.get("GROQ_API_KEY"):
        raise LLMError("找不到 GROQ_API_KEY，請先在 .env 填入金鑰。")
    import aisuite

    return aisuite.Client({"groq": {"max_retries": max_retries}})


def load_prompt(name):
    """讀取 prompts/ 裡的提示詞。"""
    return (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")


def call_llm(system, user, model=None, json_mode=False, temperature=0, used=None):
    """呼叫一次模型並回傳文字。失敗時丟出 LLMError，只說明錯誤種類。

    沒有指定 model 時使用 120b，額度不足才改用 20b；有指定時只使用該模型。
    used 可傳入 list，用來記錄實際產生內容的模型名稱。
    """
    if model:
        content = _call_once(system, user, model, json_mode, temperature)
    else:
        model = DEMO_MODEL
        try:
            # 不在 120b 上等待重試，直接改用 20b。
            content = _call_once(system, user, model, json_mode, temperature, max_retries=0)
        except LLMQuotaError:
            model = DEV_MODEL
            content = _call_once(system, user, model, json_mode, temperature)
    if used is not None:
        used.append(model.rsplit("/", 1)[-1])
    return content


def _call_once(system, user, model, json_mode, temperature, max_retries=2):
    client = _get_client(max_retries)
    options = {"response_format": {"type": "json_object"}} if json_mode else {}
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=temperature,
            reasoning_effort="low",
            max_completion_tokens=3000,
            **options,
        )
        content = response.choices[0].message.content
    except Exception as error:
        # Groq 在 JSON 模式下產生錯誤格式時會回傳 400。
        kind = LLMError
        if json_mode and _status(error) == 400:
            kind = LLMFormatError
        elif _status(error) == 429:
            kind = LLMQuotaError
        raise kind(_describe(error)) from None
    if not content:
        raise LLMError("模型沒有回傳內容，請再試一次。")
    return content


def _status(error):
    """取得 HTTP 狀態碼。AISuite 可能會把原始錯誤包起來，因此逐層尋找。"""
    while error is not None:
        status = getattr(error, "status_code", None)
        if status:
            return status
        error = error.__cause__ or error.__context__
    return None


def _describe(error):
    """將錯誤轉成安全的說明，不直接顯示原始訊息，避免洩漏金鑰。"""
    status = _status(error)
    if status == 401:
        return "金鑰無效，請檢查 .env 裡的 GROQ_API_KEY。"
    if status == 429:
        return "已達到 Groq 的使用額度，請稍後再試。"
    if status == 400:
        return "模型無法產生符合格式的內容（HTTP 400）。"
    if status:
        return f"模型服務發生錯誤（HTTP {status}）。"
    return f"無法呼叫模型（{type(error).__name__}）。"
