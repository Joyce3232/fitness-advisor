"""趨勢圖與 HTML 健身報告。只呈現其他模組算好的結果，不在這裡計算。"""

import base64
import re
from datetime import date, timedelta
from html import escape
from io import BytesIO

import matplotlib
from matplotlib import font_manager
from matplotlib.dates import AutoDateLocator, DateFormatter
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

from src.advisor import PROFILE_NAMES, TARGET_LABEL, describe_checks
from src.analysis import (
    PLATEAU_RULE, WEEK_DAYS, exercise_history, one_rm_series, period_summary, select_days, week_comparison,
)
from src.calculator import format_kg
from src.table import (
    HEADERS, OVERVIEW_HEADERS, SUMMARY_HEADERS, entries_to_rows, overview_rows, summary_rows,
)

DISCLAIMER = "本內容僅供一般健身參考，不能取代醫療或專業教練的意見。"
# HTML 與 Word 報告共用的說明文字。
SAMPLE_NOTE = "訓練紀錄為虛構資料，不是真實的個人紀錄。"
LOAD_TYPE_NOTE = "總重：含槓或器械的重量；單手：每手的重量；單邊：槓鈴一邊的槓片重量。空白代表沒有填寫。"
FORMULA_NOTE = ("訓練量 = 每次總負荷 × 次數 × 組數。1RM 是估計只能舉起 1 下的最大重量，以 Epley 公式計算，"
                "超過 12 下不估算。這是估計值，請不要直接用來挑戰最大重量。")
SKIPPED_NOTE = "只有 1 個訓練日，或是徒手動作，無法畫出趨勢。"
SINGLE, WEEK = "單次訓練", "一週"

# 依序尋找 Windows、Mac 與 Linux 可用的繁體中文字型。
CHINESE_FONTS = ["Microsoft JhengHei", "PingFang TC", "Heiti TC", "Noto Sans CJK TC", "Noto Sans TC", "Noto Sans CJK JP"]
# 顏色固定對應 1RM 的基準，不因為動作不同而改變。
COLORS = {"總重": "#3585b8", "單手": "#d97757"}
INK, MUTED, GRID, BASELINE = "#2d3129", "#5d6f49", "#e1e7dc", "#bccfbd"


def _use_chinese_font():
    installed = {font.name for font in font_manager.fontManager.ttflist}
    fonts = [name for name in CHINESE_FONTS if name in installed]
    matplotlib.rcParams["font.family"] = fonts[:1] + ["DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False


def trend_chart(entries, exercise):
    """畫出一個動作的估算 1RM 與訓練量。兩者的大小不同，因此分成上下兩張圖。"""
    days = exercise_history(entries).get(exercise)
    if not days:
        return None
    _use_chinese_font()
    figure = Figure(figsize=(8, 5.6), dpi=120, layout="constrained", facecolor="white")
    top, bottom = figure.subplots(2, 1, sharex=True)

    series = one_rm_series(days)
    for basis, points in series.items():
        _plot(top, points, COLORS[basis], basis)
    _finish(top, f"{exercise}：估算 1RM（kg）", bool(series), "沒有可以估算 1RM 的紀錄")
    if len(series) > 1:
        top.legend(frameon=False, labelcolor=MUTED, loc="upper left")

    # 資料不完整的日子訓練量會偏低，不畫出來，避免看起來像退步。
    volumes = [(day["date"], day["volume_kg"]) for day in days if day["complete"] and day["volume_kg"] is not None]
    _plot(bottom, volumes, COLORS["總重"], "訓練量")
    _finish(bottom, f"{exercise}：訓練量（kg）", bool(volumes), "沒有可以計算訓練量的紀錄")

    dates = [date.fromisoformat(day["date"]) for day in days]
    margin = max((dates[-1] - dates[0]) * 0.06, timedelta(days=1))
    bottom.set_xlim(dates[0] - margin, dates[-1] + margin)
    if len(set(dates)) <= 8:
        bottom.set_xticks(dates)
    else:
        bottom.xaxis.set_major_locator(AutoDateLocator(maxticks=8))
    bottom.xaxis.set_major_formatter(DateFormatter("%m/%d" if dates[0].year == dates[-1].year else "%Y/%m/%d"))
    return figure


def _plot(axis, points, color, label):
    if not points:
        return
    dates = [date.fromisoformat(day) for day, _ in points]
    values = [value for _, value in points]
    axis.plot(dates, values, color=color, linewidth=2, marker="o", markersize=8,
              markeredgecolor="white", markeredgewidth=1.5, label=label)
    # 只標示最高與最近一次，其他數字可以看表格。
    best = values.index(max(values))
    for index in {best, len(values) - 1}:
        axis.annotate(format_kg(values[index]), (dates[index], values[index]), xytext=(0, 9),
                      textcoords="offset points", ha="center", color=INK, fontsize=10)


def _finish(axis, title, has_data, empty_message):
    axis.set_title(title, loc="left", color=INK, fontsize=12, pad=10)
    axis.spines[["top", "right", "left"]].set_visible(False)
    axis.spines["bottom"].set_color(BASELINE)
    axis.tick_params(colors=MUTED, length=0)
    axis.margins(y=0.28)
    if has_data:
        axis.grid(axis="y", color=GRID, linewidth=0.8)
        axis.set_axisbelow(True)
        axis.yaxis.set_major_locator(MaxNLocator(5))
    else:
        axis.set_yticks([])
        axis.text(0.5, 0.5, empty_message, transform=axis.transAxes, ha="center", va="center", color=MUTED)


# ---------- HTML 報告 ----------

_STYLE = """
@page { size: A4; margin: 14mm; }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 860px; padding: 24px; color: #2d3129; background: #fff; line-height: 1.7;
  font-family: "Noto Sans TC", "Microsoft JhengHei", "PingFang TC", sans-serif; font-size: 14px; }
h1 { font-size: 21px; font-weight: 800; letter-spacing: -0.02em; margin: 0 0 4px; }
h2 { font-size: 15px; font-weight: 800; line-height: 1.3; margin: 30px 0 10px; padding-left: 8px; border-left: 3px solid #6a8d73; break-after: avoid; }
h3 { font-size: 14px; margin: 18px 0 6px; break-after: avoid; }
p, ul { margin: 6px 0; }
ul { padding-left: 22px; }
a { color: #385c43; overflow-wrap: anywhere; }
.muted { color: #5d6f49; font-size: 12px; }
.notice { border: 1px solid #e0a100; border-left-width: 6px; background: #fff9e8; padding: 10px 14px; margin: 14px 0; border-radius: 12px; }
.danger { border-color: #dc3c3d; background: #fff1f1; }
.danger h2 { margin-top: 0; padding-left: 0; border: 0; }
.numbers { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin: 16px 0; }
.numbers div { background: #f4f7f0; border: 1px solid #e1e7dc; border-radius: 14px; padding: 12px 14px; }
.numbers span { display: block; color: #5d6f49; font-size: 11px; }
.numbers strong { font-size: 21px; font-weight: 600; }
.table { overflow-x: auto; margin: 10px 0; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th, td { border-bottom: 1px solid #e1e7dc; padding: 6px 8px; text-align: left; }
th { background: #f4f7f0; color: #5d6f49; font-weight: 600; white-space: nowrap; }
tr, img, .notice, .numbers { break-inside: avoid; }
img { display: block; width: 100%; max-width: 720px; margin: 10px auto 18px; }
footer { margin-top: 32px; padding-top: 10px; border-top: 1px solid #cdd6c8; }
@media (max-width: 600px) { .numbers { grid-template-columns: repeat(2, 1fr); } body { padding: 16px; } }
@media print { body { padding: 0; max-width: none; font-size: 11pt; print-color-adjust: exact; -webkit-print-color-adjust: exact; }
  .table { overflow: visible; } table { font-size: 9pt; }
  img { max-width: 385px; margin: 4px auto 8px; } h2 { margin-top: 22px; }
  p:has(> strong:only-child) { break-after: avoid; } }
"""


def report_entries(history, end, scope):
    """取出報告範圍內的紀錄：單次訓練是當天，一週是到當天為止的 7 天。"""
    return select_days(history, end, WEEK_DAYS if scope == WEEK else 1)


def report_content(history, end, scope, result=None):
    """整理報告要用的資料，HTML 與 Word 報告共用，兩者的內容才會一致。"""
    entries = report_entries(history, end, scope)
    until_end = [entry for entry in history if entry["date"] <= end]
    names = list(dict.fromkeys(entry["exercise"] for entry in entries))
    start = (date.fromisoformat(end) - timedelta(days=WEEK_DAYS - 1)).isoformat()
    days = exercise_history(until_end)
    # 徒手動作沒有可以畫的數值，只有 1 天的紀錄也看不出變化。
    charts = [
        name for name in names
        if len(days[name]) >= 2 and any(day["best_1rm"] or day["volume_kg"] is not None for day in days[name])
    ]
    result = result or {}
    return {
        "entries": entries, "until_end": until_end, "names": names, "charts": charts,
        "skipped": [name for name in names if name not in charts],
        "period": f"{start}～{end}" if scope == WEEK else end,
        # 沒有產生建議時，仍然顯示一週的合計。
        "comparison": result.get("comparison") or (week_comparison(history, end) if scope == WEEK else []),
        "overview": [row for row in overview_rows(until_end) if row[0] in names],
        "model": "、".join(dict.fromkeys(result.get("used", []))),
    }


def build_report(history, end, scope, profile, result=None, error="", sample=False, today=None):
    """產生完整的 HTML 報告，圖片直接放在檔案中，離線也能開啟。

    result 是 advisor.advise() 的結果；無法產生建議時為 None，並以 error 說明原因，其他內容照常輸出。
    """
    content = report_content(history, end, scope, result)
    entries, until_end, period = content["entries"], content["until_end"], content["period"]
    result = result or {}

    parts = [
        f"<h1>健身報告：{escape(scope)}</h1>",
        f'<p class="muted">訓練日期：{period}　｜　產生日期：{(today or date.today()).isoformat()}</p>',
    ]
    if sample:
        parts.append(f'<div class="notice"><strong>示範報告</strong>：{SAMPLE_NOTE}</div>')
    if result.get("blocked"):
        parts.append(f'<div class="notice danger">{render_text(result["blocked"])}</div>')
    elif result.get("notice"):
        parts.append(f'<div class="notice">{render_text(result["notice"])}</div>')

    parts += ["<h2>重點摘要</h2>", _numbers(period_summary(entries))]
    parts += ["<h2>個人設定</h2>", _profile_list(profile)]

    parts += [
        "<h2>訓練紀錄</h2>", _table(HEADERS, entries_to_rows(entries)),
        f'<p class="muted">{LOAD_TYPE_NOTE}</p>',
        "<h2>計算結果</h2>", _table(SUMMARY_HEADERS, summary_rows(entries)),
        f'<p class="muted">{FORMULA_NOTE}</p>',
    ]

    parts.append("<h2>與過去比較</h2>")
    if content["comparison"]:
        parts.append(_list(content["comparison"]))
    parts.append(_table(OVERVIEW_HEADERS, content["overview"]))
    parts.append(f'<p class="muted">{escape(PLATEAU_RULE)}</p>')

    parts.append("<h2>趨勢圖</h2>")
    if content["skipped"]:
        parts.append(f'<p class="muted">{escape("、".join(content["skipped"]))}{SKIPPED_NOTE}</p>')
    parts += [_image(trend_chart(until_end, name), name) for name in content["charts"]]

    parts += _advice_parts(result, error)
    model = content["model"]
    parts.append(
        "<footer>"
        + (f"<p>訓練建議由 AI 模型（{escape(model)}）產生，數值由程式計算。</p>" if model else "<p>數值由程式計算。</p>")
        + f"<p><strong>{DISCLAIMER}</strong></p></footer>"
    )
    return (
        '<!DOCTYPE html>\n<html lang="zh-Hant">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>健身報告 {period}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n"
        + "\n".join(parts) + "\n</body>\n</html>\n"
    )


def _advice_parts(result, error):
    if result.get("blocked"):
        return []
    if not result:
        return ["<h2>建議</h2>", f'<div class="notice">這次沒有產生建議：{escape(error or "原因不明")}</div>']
    parts = []
    if result["text"]:
        parts.append(render_text(result["text"]))
        if result["goal_note"]:
            parts.append(f'<div class="notice">{render_text(result["goal_note"])}</div>')
    else:
        parts.append("<h2>建議</h2>")
    parts.append(f'<div class="muted">{render_text(describe_checks(result))}</div>')
    if result["references"]:
        parts += ["<h2>參考來源</h2>", "<ul>", *(_reference(doc) for doc in result["references"]), "</ul>"]
    return parts


def _reference(doc):
    """列出短文名稱、所有原始來源與網址，列印後也看得到網址。"""
    links = "<br>".join(
        f'{escape(title)}<br><a href="{escape(url)}">{escape(url)}</a>' for title, url in reference_sources(doc))
    accessed = f'<br><span class="muted">查閱日期：{escape(doc["accessed"])}</span>' if doc.get("accessed") else ""
    return f"<li><strong>[{escape(doc['doc_id'])}] {escape(doc['title'])}</strong><br>{links}{accessed}</li>"


def summary_items(summary):
    """重點摘要的四個數字與說明，HTML 與 Word 報告共用。"""
    volume = "—" if summary["volume_kg"] is None else f"{format_kg(summary['volume_kg'])} kg"
    items = [("訓練天數", f"{summary['days']} 天"), ("動作", f"{summary['exercises']} 種"),
             ("總組數", f"{summary['sets']} 組"), ("合計訓練量", volume)]
    note = "" if summary["complete"] else "有資料沒有填寫，總組數與訓練量可能偏低。"
    return items, note + "徒手動作不列入訓練量。"


def profile_lines(profile):
    lines = []
    for name, label in PROFILE_NAMES.items():
        value = profile.get(name)
        value = "、".join(value) if isinstance(value, list) else value
        lines.append(f"{label.split('（')[0]}：{value or '未填寫'}{' 天' if name == 'days_per_week' and value else ''}")
    target = profile.get("target_reps")
    lines.append(f"{TARGET_LABEL}：{f'{target} 下' if target else '未填寫'}")
    return lines


def reference_sources(doc):
    """短文的所有原始來源 (名稱, 網址)。"""
    sources = [(doc["source_title"], doc["source_url"])]
    number = 2
    while f"source{number}_url" in doc:
        sources.append((doc[f"source{number}_title"], doc[f"source{number}_url"]))
        number += 1
    return sources


def _numbers(summary):
    items, note = summary_items(summary)
    cells = "".join(f"<div><span>{label}</span><strong>{value}</strong></div>" for label, value in items)
    return f'<div class="numbers">{cells}</div><p class="muted">{note}</p>'


def _profile_list(profile):
    return _list(profile_lines(profile))


def _list(lines):
    return "<ul>" + "".join(f"<li>{escape(line)}</li>" for line in lines) + "</ul>"


def _table(headers, rows):
    head = "".join(f"<th>{escape(name)}</th>" for name in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _image(figure, name):
    buffer = BytesIO()
    figure.savefig(buffer, format="png")
    data = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f'<img alt="{escape(name)}的估算 1RM 與訓練量趨勢圖" src="data:image/png;base64,{data}">'


def render_text(text):
    """將建議的標題、粗體與清單轉成 HTML。先轉換特殊字元，模型或使用者的文字不會變成程式碼。"""
    blocks, bullets = [], []

    def close_list():
        if bullets:
            blocks.append("<ul>" + "".join(f"<li>{item}</li>" for item in bullets) + "</ul>")
            bullets.clear()

    for line in text.splitlines():
        line = line.strip()
        content = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escape(line))
        heading = re.match(r"#{1,6}\s+(.+)", content)
        bullet = re.match(r"[-*]\s+(.+)", content)
        if bullet:
            bullets.append(bullet[1])
            continue
        close_list()
        if heading:
            blocks.append(f"<h2>{heading[1]}</h2>")
        elif line:
            blocks.append(f"<p>{content}</p>")
    close_list()
    return "\n".join(blocks)
