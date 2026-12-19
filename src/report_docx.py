"""Word（.docx）健身報告。內容與 HTML 報告相同，資料由 src/report.py 的共用函式整理。"""

import re
from datetime import date
from io import BytesIO

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from src.advisor import describe_checks
from src.analysis import PLATEAU_RULE, period_summary
from src.report import (
    DISCLAIMER, FORMULA_NOTE, LOAD_TYPE_NOTE, SAMPLE_NOTE, SKIPPED_NOTE,
    profile_lines, reference_sources, report_content, summary_items, trend_chart,
)
from src.table import HEADERS, OVERVIEW_HEADERS, SUMMARY_HEADERS, entries_to_rows, summary_rows

# 顏色與 HTML 報告相同（見 網頁風格說明.md）。
INK, MUTED, SAGE = RGBColor(0x2D, 0x31, 0x29), RGBColor(0x5D, 0x6F, 0x49), RGBColor(0x38, 0x5C, 0x43)
WARNING, DANGER = RGBColor(0x8A, 0x5A, 0x00), RGBColor(0xB4, 0x23, 0x18)
HEADER_FILL = "F4F7F0"
# Windows 的繁體中文字型；電腦沒有這個字型時，Word 會改用其他字型顯示。
FONT = "Microsoft JhengHei"


def build_docx(history, end, scope, profile, result=None, error="", sample=False, today=None):
    """產生 Word 報告，回傳檔案內容（位元組）。參數與 report.build_report 相同。"""
    content = report_content(history, end, scope, result)
    result = result or {}
    document = Document()
    _setup(document)

    document.add_heading(f"健身報告：{scope}", level=1)
    _note(document, f"訓練日期：{content['period']}　｜　產生日期：{(today or date.today()).isoformat()}")
    if sample:
        _callout(document, "示範報告：" + SAMPLE_NOTE, WARNING)
    if result.get("blocked"):
        _callout(document, result["blocked"], DANGER)
    elif result.get("notice"):
        _callout(document, result["notice"], WARNING)

    document.add_heading("重點摘要", level=2)
    items, note = summary_items(period_summary(content["entries"]))
    _table(document, [label for label, _ in items], [[value for _, value in items]])
    _note(document, note)

    document.add_heading("個人設定", level=2)
    for line in profile_lines(profile):
        _bullet(document, line)

    document.add_heading("訓練紀錄", level=2)
    _table(document, HEADERS, entries_to_rows(content["entries"]))
    _note(document, LOAD_TYPE_NOTE)
    document.add_heading("計算結果", level=2)
    _table(document, SUMMARY_HEADERS, summary_rows(content["entries"]))
    _note(document, FORMULA_NOTE)

    document.add_heading("與過去比較", level=2)
    for line in content["comparison"]:
        _bullet(document, line)
    _table(document, OVERVIEW_HEADERS, content["overview"])
    _note(document, PLATEAU_RULE)

    document.add_heading("趨勢圖", level=2)
    if content["skipped"]:
        _note(document, "、".join(content["skipped"]) + SKIPPED_NOTE)
    for name in content["charts"]:
        buffer = BytesIO()
        trend_chart(content["until_end"], name).savefig(buffer, format="png")
        document.add_picture(buffer, width=Cm(15))

    _advice(document, result, error)
    model = content["model"]
    document.add_paragraph(f"訓練建議由 AI 模型（{model}）產生，數值由程式計算。" if model else "數值由程式計算。")
    document.add_paragraph().add_run(DISCLAIMER).bold = True

    output = BytesIO()
    document.save(output)
    return output.getvalue()


def _setup(document):
    """A4、較窄的邊界，並讓中文也使用指定字型。"""
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(1.8))
    for name in ("Normal", "Heading 1", "Heading 2", "Heading 3"):
        style = document.styles[name]
        style.font.name = FONT
        # Word 的中文字型要另外設定 eastAsia，否則中文會用預設字型。
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
        style.font.color.rgb = INK
    document.styles["Normal"].font.size = Pt(10.5)
    document.styles["Heading 1"].font.size = Pt(18)
    document.styles["Heading 2"].font.size = Pt(13)
    document.styles["Heading 2"].font.color.rgb = SAGE
    document.styles["Heading 3"].font.size = Pt(11)


def _advice(document, result, error):
    if result.get("blocked"):
        return
    if not result:
        document.add_heading("建議", level=2)
        _callout(document, f"這次沒有產生建議：{error or '原因不明'}", WARNING)
        return
    if result["text"]:
        _markdown(document, result["text"])
        if result["goal_note"]:
            _callout(document, result["goal_note"], WARNING)
    else:
        document.add_heading("建議", level=2)
    _markdown(document, describe_checks(result), muted=True)
    if result["references"]:
        document.add_heading("參考來源", level=2)
        for doc in result["references"]:
            paragraph = _bullet(document, "")
            paragraph.add_run(f"[{doc['doc_id']}] {doc['title']}").bold = True
            for title, url in reference_sources(doc):
                paragraph.add_run(f"\n{title}\n{url}")
            if doc.get("accessed"):
                _style_run(paragraph.add_run(f"\n查閱日期：{doc['accessed']}"), MUTED)


def _markdown(document, text, muted=False):
    """將建議的標題、粗體與清單轉成 Word 格式。模型的文字只當成一般文字，不會變成格式以外的內容。"""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        heading = re.match(r"#{1,6}\s+(.+)", line)
        bullet = re.match(r"[-*]\s+(.+)", line)
        if heading:
            document.add_heading(heading[1].replace("**", ""), level=2)
            continue
        paragraph = _bullet(document, "") if bullet else document.add_paragraph()
        for index, part in enumerate(re.split(r"\*\*(.+?)\*\*", bullet[1] if bullet else line)):
            run = paragraph.add_run(part)
            run.bold = index % 2 == 1
            if muted:
                _style_run(run, MUTED)


def _bullet(document, text):
    return document.add_paragraph(text, style="List Bullet")


def _note(document, text):
    _style_run(document.add_paragraph().add_run(text), MUTED)


def _callout(document, text, color):
    """提醒文字：加上左側色條，與 HTML 報告的提醒框相同用途。"""
    paragraph = document.add_paragraph()
    border = OxmlElement("w:pBdr")
    left = OxmlElement("w:left")
    for key, value in (("val", "single"), ("sz", "24"), ("space", "8"), ("color", str(color))):
        left.set(qn(f"w:{key}"), value)
    border.append(left)
    paragraph._p.get_or_add_pPr().append(border)
    for index, part in enumerate(re.split(r"\*\*(.+?)\*\*", text.replace("\n\n", "\n"))):
        run = paragraph.add_run(part)
        run.bold = index % 2 == 1
        _style_run(run, color)


def _style_run(run, color, size=None):
    run.font.color.rgb = color
    run.font.size = size or Pt(9.5)


def _table(document, headers, rows):
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for cell, name in zip(table.rows[0].cells, headers):
        _cell(cell, name, header=True)
    for row in rows:
        for cell, value in zip(table.add_row().cells, row):
            _cell(cell, "" if value is None else str(value))
    # 日期欄放寬，避免「2026-12-07」折成兩行。
    if headers[0] == "日期":
        for cell in table.columns[0].cells:
            cell.width = Cm(2.4)


def _cell(cell, text, header=False):
    run = cell.paragraphs[0].add_run(text)
    run.font.size = Pt(8.5)
    if header:
        run.bold = True
        run.font.color.rgb = MUTED
        shading = OxmlElement("w:shd")
        shading.set(qn("w:val"), "clear")
        shading.set(qn("w:fill"), HEADER_FILL)
        cell._tc.get_or_add_tcPr().append(shading)
