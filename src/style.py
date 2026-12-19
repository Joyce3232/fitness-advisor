"""網頁的主題與樣式。報告的樣式在 src/report.py，兩邊使用相同的主色與字型。

顏色、字級與元件的規則寫在 網頁風格說明.md。
"""

import gradio as gr

# 使用電腦內建的中文字型，不用從外部網站下載。沒有 Noto Sans TC 時依序使用後面的字型。
FONTS = ["Noto Sans TC", "Microsoft JhengHei", "PingFang TC", "sans-serif"]

GREEN = gr.themes.Color(
    name="sage", c50="#f4f7f0", c100="#ecf3e8", c200="#d9e4d6", c300="#bccfbd", c400="#8fac96", c500="#6a8d73",
    c600="#4f7359", c700="#385c43", c800="#2d4a36", c900="#243a2b", c950="#18271d",
)
NEUTRAL = gr.themes.Color(
    name="moss", c50="#f8faf6", c100="#eff2e9", c200="#e1e7dc", c300="#cdd6c8", c400="#95a28a", c500="#5d6f49",
    c600="#4b5548", c700="#394238", c800="#2a322b", c900="#202721", c950="#171c18",
)
TEXT = gr.themes.Size(name="compact", xxs="10px", xs="11px", sm="12px", md="13px", lg="15px", xl="19px", xxl="21px")

# 顏色都使用 CSS 變數，深淺兩種模式的值寫在下方 CSS 的開頭。
_OPTIONS = dict(
    body_background_fill="transparent", body_text_color="var(--ink)", body_text_color_subdued="var(--muted)",
    border_color_primary="var(--line)", background_fill_primary="var(--field)", background_fill_secondary="var(--soft)",
    block_background_fill="transparent", block_border_width="0px", block_shadow="none",
    block_title_background_fill="none", block_title_text_color="var(--ink)", block_info_text_color="var(--muted)",
    block_label_background_fill="none", block_label_border_width="0px", block_label_text_color="var(--ink)",
    input_background_fill="var(--field)", input_background_fill_focus="var(--field)",
    input_border_width="1px", input_border_color="var(--line-strong)", input_border_color_focus="var(--accent)",
    input_shadow="none", input_shadow_focus="0 0 0 3px var(--line)", input_placeholder_color="var(--placeholder)",
    checkbox_background_color="var(--field)", checkbox_border_width="1px", checkbox_border_color="var(--placeholder)",
    checkbox_label_background_fill="var(--field)", checkbox_label_background_fill_hover="var(--soft)",
    checkbox_label_background_fill_selected="var(--selected)",
    checkbox_label_border_width="1px", checkbox_label_border_color="var(--line-strong)",
    checkbox_label_border_color_selected="var(--accent)",
    checkbox_label_text_color="var(--ink)", checkbox_label_text_color_selected="var(--accent-ink)", checkbox_label_shadow="none",
    button_primary_background_fill="#4f7359", button_primary_background_fill_hover="var(--button-hover)",
    button_primary_text_color="white", button_primary_shadow="none",
    button_secondary_background_fill="var(--field)", button_secondary_background_fill_hover="var(--selected)",
    button_secondary_border_color="var(--line-strong)", button_secondary_text_color="var(--muted)", button_secondary_shadow="none",
    table_even_background_fill="var(--field)", table_odd_background_fill="var(--soft)", table_border_color="var(--line)",
    table_text_color="var(--ink)", link_text_color="var(--accent-ink)", link_text_color_hover="var(--accent)",
)
THEME = gr.themes.Soft(primary_hue=GREEN, secondary_hue=GREEN, neutral_hue=NEUTRAL, text_size=TEXT, font=FONTS, font_mono=FONTS)
THEME.set(
    **_OPTIONS, **{f"{name}_dark": value for name, value in _OPTIONS.items() if hasattr(THEME, f"{name}_dark")},
    block_title_padding="0", block_title_text_weight="600", block_title_text_size="12px", block_info_text_size="11px",
    block_label_text_weight="600", checkbox_label_text_weight="500", input_radius="12px",
    button_large_radius="999px", button_large_text_size="13px", button_large_text_weight="700", button_large_padding="9px 20px",
)

# 第一次開啟時跟隨電腦設定；按過切換按鈕後，記住這個瀏覽器的選擇。只保存深色或淺色，不含訓練資料。
_LABEL_JS = "const b = document.querySelector('#theme-button'); if (b) b.textContent = " \
            "document.body.classList.contains('dark') ? '切換淺色' : '切換深色';"
LOAD_THEME_JS = """() => {
  const saved = localStorage.getItem('fitness-theme');
  if (saved) document.body.classList.toggle('dark', saved === 'dark');
  %s
}""" % _LABEL_JS
TOGGLE_THEME_JS = """() => {
  const dark = document.body.classList.toggle('dark');
  localStorage.setItem('fitness-theme', dark ? 'dark' : 'light');
  %s
}""" % _LABEL_JS

CSS = """
/* 主題的變數定義在 :root，所以淺色的值也要放在 :root 才會生效 */
:root { color-scheme: light;
  --page: linear-gradient(180deg, #f7f5ec 0%, #eef0dd 38%, #e3e8cd 68%, #d6dfc0 100%);
  --panel: rgba(248, 252, 248, 0.97); --solid-panel: #f8fcf8; --field: #ffffff; --soft: #f4f7f0; --selected: #e6efe3; --track: rgba(106, 141, 115, 0.14); --tab: #ffffff;
  --ink: #2d3129; --muted: #5d6f49; --placeholder: #6f7d62; --accent: #6a8d73; --accent-ink: #385c43; --button-hover: #385c43;
  --line: rgba(106, 141, 115, 0.18); --line-strong: rgba(106, 141, 115, 0.32); --shadow: 0 12px 30px rgba(31, 46, 37, 0.06); }
:root:has(body.dark) { color-scheme: dark; }
body.dark {
  --page: linear-gradient(180deg, #1d241f 0%, #18201b 45%, #121814 100%);
  --panel: rgba(32, 40, 34, 0.97); --solid-panel: #202822; --field: #28312a; --soft: #2d372f; --selected: #38493c; --track: rgba(143, 179, 153, 0.1); --tab: #3d5042;
  --ink: #e7ece1; --muted: #afbea6; --placeholder: #98a78f; --accent: #8fb399; --accent-ink: #c3dcc8; --button-hover: #628a6d;
  --line: rgba(160, 190, 168, 0.16); --line-strong: rgba(160, 190, 168, 0.3); --shadow: 0 12px 30px rgba(0, 0, 0, 0.25); }

body { background: var(--page) fixed !important; min-height: 100vh; }
gradio-app { background: none !important; }
.gradio-container { width: 100% !important; max-width: 1480px !important; margin: 0 auto !important; }
.prose { line-height: 1.65; }

/* 頁首：標題在左，資料來源與深淺色切換在右 */
.topbar { align-items: center; flex-wrap: nowrap !important; gap: 20px !important; padding: 4px 4px 0; }
.topbar > .header { flex: 1 1 0 !important; min-width: 0 !important; padding: 0 !important; overflow: visible !important; }
.topbar .form { background: none !important; border: 0 !important; box-shadow: none !important; flex: 0 1 auto !important; min-width: 0 !important; }
.topbar .source { padding: 0 !important; }
.topbar > .theme-button { flex: 0 0 auto !important; min-width: 0 !important; }
.header h1 { margin: 0 0 2px !important; font-size: 21px !important; font-weight: 800 !important; letter-spacing: -0.02em; }
.header p { margin: 0 !important; font-size: 12px !important; color: var(--muted); }
.footnote p { font-size: 11px !important; color: var(--muted); }

/* 左右並排：左邊輸入，右邊結果。畫面較窄時改成上下排列 */
.split { display: grid !important; grid-template-columns: minmax(250px, 2fr) minmax(0, 3fr); align-items: start; gap: 14px !important; }
.split.even { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 24px !important; }
.split > * { min-width: 0 !important; }
.stack { gap: 14px !important; }

/* 每個步驟都放在相同樣式的面板中 */
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; box-shadow: var(--shadow);
  padding: 20px !important; gap: 14px !important; }
.card .block, .card .form { padding-left: 0 !important; padding-right: 0 !important; box-shadow: none !important; }
.card .form { background: none !important; border: 0 !important; }
.card > .form { gap: 16px !important; }
.card > .form > .block { padding-top: 0 !important; padding-bottom: 0 !important; }
.card .block:has(> .prose), .card .block:has(h2) { overflow: visible !important; }  /* 標題不需要捲軸 */
label:has(> input[type="radio"]), label:has(> input[type="checkbox"]):not(.checkbox-container) { border-radius: 9px !important; }

/* 標題左側的綠色短線 */
.card h2 { display: flex; align-items: center; margin: 0 !important; line-height: 1.5 !important; font-size: 15px !important; font-weight: 800 !important; }
.card h2::before { content: ""; flex: none; width: 3px; height: 14px; margin-right: 8px; border-radius: 2px; background: var(--accent); }

/* 建議是主要閱讀內容，字比操作介面大一點 */
.card .advice .prose { font-size: 14px; line-height: 1.75; }
.card .advice h2 { margin: 18px 0 6px !important; }

/* 趨勢圖是白底圖片。深色模式時反轉明暗並保留色相，背景會融入面板 */
.chart img { border-radius: 12px; }
.dark .chart img { filter: invert(1) hue-rotate(180deg); mix-blend-mode: screen; }

/* 表格標題與欄位標籤使用相同樣式 */
.card .table-wrap + .label, .card .header-row .label p, .card .header-row .label {
  color: var(--ink) !important; font-weight: 600 !important; font-size: 12px !important; }
/* 欄位名稱不換行，放不下時表格可以左右捲動 */
.card th, .card th * { white-space: nowrap !important; }
.card .gallery { margin-top: 4px; }
.card .label:has(+ .gallery) { color: var(--ink) !important; font-weight: 600; }

/* 說明文字：平常收合 */
.card .help { border: 1px solid var(--line) !important; border-radius: 12px !important;
  padding: 8px 14px !important; background: var(--soft) !important; }

/* 分頁：分段式切換鈕 */
.tab-container[role="tablist"] { display: flex; gap: 4px; height: auto !important; padding: 4px !important; border-radius: 12px;
  background: var(--track); }
.tab-container[role="tablist"]::after { display: none !important; }
.tab-container button[role="tab"] { flex: 1; justify-content: center; height: 38px !important; padding: 6px 8px !important;
  border: 0 !important; border-radius: 9px !important; font-size: 14px !important; font-weight: 600 !important; color: var(--muted) !important; }
.tab-container button[role="tab"]::after { display: none !important; }
.tab-container button[role="tab"].selected { background: var(--tab) !important; color: var(--accent-ink) !important;
  box-shadow: 0 1px 5px rgba(42, 66, 47, 0.08); }
.tabitem { padding: 14px 0 0 !important; border: 0 !important; background: none !important; }

/* 主要按鈕統一放在面板右下角，手機則填滿寬度 */
.action { align-self: flex-end; width: auto !important; min-width: 160px !important; flex-grow: 0 !important; }
.actions { justify-content: flex-end; gap: 8px !important; }
.card .hint p { font-size: 11px !important; color: var(--muted); }
@media (max-width: 1000px) {
  .card { padding: 16px !important; }
  .split.even { gap: 16px !important; }
  .action { min-width: 120px !important; }
}
@media (max-width: 640px) {
  .split, .split.even { grid-template-columns: minmax(0, 1fr); }
  .topbar { flex-wrap: wrap !important; }
  .topbar > .header { flex-basis: 100% !important; }
  .topbar { gap: 12px !important; padding-bottom: 10px; }
  .action { width: 100% !important; }
  .tab-container button[role="tab"] { font-size: 13px !important; }
  /* iPhone 點選小於 16px 的輸入框時會自動放大畫面 */
  .card textarea, .card input:not([type="radio"]):not([type="checkbox"]) { font-size: 16px !important; }
}

/* 問健身顧問：右側可以收合的側欄，開關按鈕固定在畫面右下角 */
.sidebar.chat { background: var(--solid-panel) !important; border-left: 1px solid var(--line); box-shadow: var(--shadow); }
.sidebar.chat .toggle-button { top: auto !important; bottom: 20px !important; left: auto !important; right: calc(100% + 12px) !important;
  width: auto !important; height: 44px !important; padding: 0 18px !important; border-radius: 999px !important;
  background: var(--accent) !important; color: var(--field) !important; box-shadow: var(--shadow); white-space: nowrap;
  transform: none !important; }  /* Gradio 會把右側的按鈕旋轉 180 度，文字會上下顛倒 */
.sidebar.chat .toggle-button:hover { background: var(--button-hover) !important; }
.sidebar.chat .toggle-button .chevron { display: none; }
.sidebar.chat .toggle-button::after { content: "💬 問健身顧問"; font-size: 14px; font-weight: 700; }
.sidebar.chat.open .toggle-button::after { content: "✕ 收起"; }
/* 窄畫面的側欄會填滿寬度，收起按鈕改放在側欄右上角，避免跑到畫面外 */
@media (max-width: 768px) {
  .sidebar.chat.open .toggle-button { top: 12px !important; bottom: auto !important; right: 12px !important; }
}
"""
