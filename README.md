# 健身阻力訓練 AI 顧問

給沒有教練、想定期健身的新手使用。用平常的說法輸入訓練紀錄，系統會整理成表格、計算訓練量與 1RM（估計只能舉起 1 下的最大重量），再根據訓練知識庫寫出有引用來源的建議，並匯出 HTML 與 Word 健身報告。

> 本內容僅供一般健身參考，不能取代醫療或專業教練的意見。

## 線上展示

- [Colab 展示版](https://colab.research.google.com/drive/1N7nQn8ZDd0dINPMi8-slDvDzV0yyPj7z?usp=sharing)：已保存執行結果，不執行也能看到。想自己操作時，依序執行第 1 節的三格（準備環境、載入金鑰、開啟網頁），網頁會出現在筆記本中。
- 展示只使用虛構的示範資料。

## 主要功能

1. **AI 解析紀錄**：把「臥推 60 公斤 4 組 8 下」整理成表格，沒寫到的資料留空，由使用者確認。
2. **Python 計算**：訓練量、Epley 公式估算 1RM、與上次比較、判斷可能停滯。所有數字都不是 AI 算的。
3. **RAG 訓練建議**：從 20 篇根據文獻改寫的知識短文中檢索，AI 先規劃重點再撰寫建議。
4. **自動檢查**：引用、數字、動作與安全規則，沒通過就要求 AI 重寫，最多 2 次。
5. **安全優先**：提到疼痛時不建議加重；胸痛、呼吸困難等嚴重症狀時不產生建議，直接提醒就醫。
6. **問健身顧問**：右下角的對話欄，根據知識庫回答訓練問題並附上來源。
7. **健身報告**：單次或一週，HTML 與 Word 兩種格式。

## 使用技術

Gradio、Groq（`gpt-oss-120b`，額度不足時改用 `gpt-oss-20b`）、AISuite、sentence-transformers（`google/embeddinggemma-2`）、FAISS、Matplotlib、python-docx。

## 在自己的電腦執行

需要 Python 3.11 和自己的 Groq 金鑰。

1. 下載這個 repository。
2. 執行安裝檔：Windows 為 `setup.bat`，Mac 為 `setup.command`。
3. 安裝檔會建立 `.env`，打開後在 `GROQ_API_KEY=` 後面填入金鑰。
4. 用虛擬環境的 Python 執行 `app.py`，瀏覽器會開啟網頁。

詳細步驟、測試方式與常見錯誤請看 [使用說明.md](使用說明.md)。專案規範（計算規則、檢查規則、安全規則）在 [AGENTS.md](AGENTS.md)。

## 資料夾

| 位置 | 內容 |
| --- | --- |
| `app.py` | 網頁介面 |
| `src/` | 計算、解析、檢索、建議、檢查與報告 |
| `prompts/` | 給模型的解析、規劃、撰寫與問答規則 |
| `knowledge/` | 知識短文與 FAISS 索引 |
| `data/sample/` | 虛構的示範紀錄 |
| `tests/` | 單元測試與評估結果 |
| `demo.ipynb` | Colab 展示版 |
