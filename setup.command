#!/bin/bash
# Mac 安裝檔：建立虛擬環境、安裝套件並執行測試。可以重複執行。

cd "$(dirname "$0")" || exit 1
VENV="$HOME/venvs/fitness-advisor"
PYTHON="$VENV/bin/python"

fail() {
    echo
    echo "[失敗] $1"
    exit 1
}

echo "[1/4] 建立虛擬環境"
if [ -x "$PYTHON" ]; then
    echo "已經有虛擬環境，直接使用：$VENV"
else
    command -v python3.11 >/dev/null 2>&1 || fail "找不到 Python 3.11，請先到 python.org 安裝。"
    python3.11 -m venv "$VENV" || fail "無法建立虛擬環境。"
fi

echo "[2/4] 安裝套件，可能需要幾分鐘"
"$PYTHON" -m pip install --disable-pip-version-check -q -r requirements.txt || fail "套件安裝失敗，請檢查網路後再試一次。"

echo "[3/4] 檢查 .env"
if [ -f .env ]; then
    echo "已經有 .env，不會更動內容。"
else
    cp .env.example .env || fail "無法建立 .env。"
    echo "已建立 .env，請打開後填入 GROQ_API_KEY。"
fi

echo "[4/4] 執行測試"
"$PYTHON" -m unittest discover tests || fail "測試沒有通過，請查看上面的訊息。"

echo
echo "[完成] 這台電腦可以執行專案了。"
