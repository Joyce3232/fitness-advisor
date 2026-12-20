"""以 CSV 保存使用者確認過的訓練紀錄。

只保存原始資料，1RM 與訓練量每次重新計算（AGENTS.md 第 4.3 節）。
檔案為 UTF-8（含 BOM），用 Excel 開啟時中文才不會變成亂碼。
"""

import csv
import hashlib
import os
import shutil
import threading
from datetime import date

from src.llm import ROOT
from src.parser import FIELDS
from src.table import LOAD_LABELS, entries_to_rows, rows_to_entries

PRIVATE_LOG = ROOT / "data" / "private" / "training_log.csv"
SAMPLE_LOG = ROOT / "data" / "sample" / "training_log.csv"
TRIAL_LOG = ROOT / "data" / "trial" / "training_log.csv"  # 公開網址的訪客共用，和個人紀錄分開

# 公開網址可能有多人同時儲存，一次只處理一個寫入，避免互相覆蓋。
_WRITE_LOCK = threading.Lock()


class StorageError(Exception):
    """無法讀取或儲存紀錄。訊息可以直接顯示給使用者。"""


def load_log(path):
    """讀取所有紀錄，依日期排序；檔案不存在時回傳空的 list。內容不正確時不略過，直接說明。"""
    if not path.exists():
        return []
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            if tuple(reader.fieldnames or ()) != FIELDS:
                raise StorageError(f"{path.name} 的欄位不正確，請不要修改第一列的欄位名稱。")
            raw = list(reader)
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise StorageError(f"無法讀取 {path.name}，請先關閉正在使用它的程式，或確認 iCloud 已下載完成。") from error
    for number, row in enumerate(raw, start=2):
        if None in row or None in row.values() or row["load_type"] not in ("", *LOAD_LABELS):
            raise StorageError(f"{path.name} 第 {number} 列的格式不正確。")
    # 沿用確認表格的轉換與檢查，避免手動改過的 CSV 產生錯誤的計算結果。
    rows = entries_to_rows([{name: row[name] or None for name in FIELDS} for row in raw])
    entries, errors, _ = rows_to_entries(rows, date.today())
    if errors:
        raise StorageError(f"{path.name} 有不正確的資料：" + "；".join(errors[:5]))
    return _sorted(entries)


def _sorted(entries):
    return sorted(entries, key=lambda entry: entry["date"])


def add_entries(path, entries):
    """加入新的紀錄，完全相同的不重複加入。回傳 (加入的筆數, 略過的筆數)。"""
    with _WRITE_LOCK:
        saved = load_log(path)
        new = without_duplicates(entries, saved)
        if new:
            _write(path, _sorted(saved + new))
    return len(new), len(entries) - len(new)


def without_duplicates(entries, saved):
    """移除已經存在的紀錄。同一次輸入中重複的列可能是真的做了兩次，因此保留。"""
    return [entry for entry in entries if entry not in saved]


def replace_log(path, entries, version):
    """以修改後的內容取代整份紀錄，並先備份成 .bak。

    version 是載入時的 log_version()；檔案在這之後變動過時不覆寫，避免蓋掉新的紀錄。
    """
    if not entries:
        raise StorageError("表格沒有資料，為了避免誤刪，沒有儲存。")
    with _WRITE_LOCK:
        if version != log_version(path):
            raise StorageError("紀錄在載入後已經變動，請先按「重新載入」再修改。")
        try:
            if path.exists():
                shutil.copyfile(path, path.with_name(path.name + ".bak"))
        except OSError as error:
            raise StorageError("無法備份原本的紀錄，所以沒有儲存。") from error
        _write(path, _sorted(entries))


def log_version(path):
    """以檔案內容的雜湊值判斷紀錄是否變動。"""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""
    except OSError as error:
        raise StorageError(f"無法讀取 {path.name}。") from error


def _write(path, entries):
    """先寫入暫存檔再取代，避免寫到一半中斷而損壞原本的紀錄。"""
    temporary = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, FIELDS)
            writer.writeheader()
            writer.writerows(entries)
        os.replace(temporary, path)
    except OSError as error:
        raise StorageError(f"無法儲存 {path.name}，請先關閉正在使用它的程式（例如 Excel）再試一次。") from error
