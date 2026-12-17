# 01 — 腳本與 `video-spec.json` 規格

一個專案只需要一份 `video-spec.json` 當唯一正本（Single Source of Truth）。字幕、配音、時間軸、渲染與混音都從它推導；不要另外手寫字幕檔。

## 檔案位置慣例

```
projects/<client-slug>/
  video-spec.json
  capture-plan.json           # 選用，capture_ui.mjs 的截圖計畫
  assets/screens/
    01-login-empty.png
    02-dashboard.png
    coords.json               # 百分比座標 {key: {x,y,w,h,cx,cy}}
  assets/narrator.jpg         # 選用，或用 ../../assets/defaults/narrator-avatar.jpg
  work/                       # 引擎產物（frames、audio、broll-manifest、qa、raw-video）
  out/                        # 最終 MP4
```

相對路徑都相對於 `video-spec.json` 所在資料夾。`project_slug` 必須是小寫 ASCII kebab-case（如 `acme-crm-demo`）。

## 頂層欄位

| 欄位 | 必填 | 說明 |
|---|---|---|
| `project_slug` | 是 | 小寫 kebab-case，用於輸出檔名 |
| `version_tag` | 否 | 版本後綴，預設 `v1`（可用 `--version-tag` 覆蓋） |
| `aspect` | 否 | 目前固定 `16:9`（1920×1080）；v1.0 不支援 `9:16` |
| `brand` | 是 | `name`、`product_label`、`browser_url`、`accent`、`gold`、`paper`；`accent/gold/paper` 為 CSS 顏色 |
| `assets` | 是 | `screens_dir`、`coords_file`、`narrator_image` |
| `voice` | 是 | 配音 provider 與發音、停頓設定，詳見 `04-voice-qa.md` |
| `gflow` | 否 | `opening_shot` 與 `laptop_shot` 的素材與生成設定，詳見 `03-gflow-broll.md` |
| `audio` | 否 | `mode`（`both`/`full`/`vo-only`/`vo-bgm`/`vo-sfx`）、`bgm`、`bgm_idle_db`、`bgm_duck_db`、`sfx_density`、`sfx_gain_db`，詳見 `05-audio-mix.md` |
| `chapters` | 是 | 章節陣列；每個章節有 `number`、`type`、`segments` 與型別專屬欄位 |

## 章節型別與畫面行為

| `type` | 用途 | 必要欄位 | 畫面行為 |
|---|---|---|---|
| `opening_pain` | 開場痛點 | `kicker`、`pain_title`、`pain_cards[{title,desc,color}]`、`segments` | 用 `opening_shot` frames 當背景；**第 2 個 segment 開始時**才淡入痛點標題與卡片，所以至少放 2 個 segment。卡片依序彈出。 |
| `laptop_intro` | 筆電外觀＋登入操作 | `pill`、`sub`、`title`、`browser_label`、`guide_header`、`guide_cards[{kicker,title,desc}]`、`segments` | 第 1 個 segment 在筆電螢幕內播放 `actions`（用 `laptop_shot` frames 與量到的綠幕 slot）；第 2 個 segment 開始鏡頭拉近切到全螢幕 UI 展示（`sceneDemo`）。 |
| `ui_walkthrough` | 全螢幕功能導覽 | 同上，加 `pill_gold`（可選） | 接續全螢幕展示；畫面、游標、spotlight、guide cards 全部由各 segment 的 `actions` 驅動。 |
| `closing_cta` | 結尾行動呼籲 | `badge`、`title`、`subtitle`、`chips[{icon,title,desc}]`、`backdrop_screen`（選用，預設 `"03"`）、`segments` | 鏡頭縮回筆電桌面並顯示 `backdrop_screen` 對應的截圖，再浮現 CTA 卡與 chips。`icon` 可用 `dollar`、`pin`、`alert`、`file`、`check`、`shield`、`clock`。 |

建議用 `templates/proposal-hybrid-c.json`（90 秒、四章）或 `templates/quick-pitch-60s.json`（60 秒、三章）起手。`examples/starter-demo/video-spec.json` 是最小可跑範例。

## Segment、clauses 與 SSOT

```json
{
  "id": "d03",
  "title": "這句可覆蓋章節 title（選用）",
  "clauses": ["我們先做出這套系統雛形，", "直接操作給您看。"],
  "actions": [ ... ]
}
```

- `id` 在整份 spec 必須唯一；配音快取檔名為 `work/audio/raw/<id>.wav`。
- `clauses` 是字幕唯一正本，**逐句合成**。字幕 = `"".join(clauses)`；不要另外寫 `subtitle` 欄位（若寫了且不同，`validate_spec` 會報 SSOT violation）。
- 一句 clause 建議 14–22 個中文字；`clauses` 每項以標點結尾，停頓約 0.28 秒。講太長會讓單一投影片畫面停留過久。
- 需要在 TTS 念法與字幕不同時，用 `voice.pronunciation_map`（如 `{"商行":"商航","90%":"百分之九十"}`），不要改字幕文字。
- 每個章節至少 1 個 segment；`opening_pain` 建議 2 個、`laptop_intro` 需 2 個才有全螢幕拉近；`ui_walkthrough` 通常 1–3 個；`closing_cta` 1 個。整體 90 秒約 10–14 句。

## 畫面動作 `actions`

`actions` 放在 `laptop_intro` 第 1 個 segment（只在筆電螢幕內移動游標）或 `laptop_intro` 第 2 個／`ui_walkthrough` 的 segment（全螢幕展示）。時間相對於該 segment 的開始與長度：

| 欄位 | 說明 |
|---|---|
| `at` | 0–1，動作發生的相對時間比例（預設 0）；也可用 `at_sec` 指定秒數 |
| `screen` | 要顯示的截圖 key：檔名開頭的數字（`01`）或完整檔名去副檔名（`01-login-empty`） |
| `cursor_from` / `cursor_to` | 游標起迄：coord key 字串、百分比座標 `[x,y]`、或省略。省略時 `cursor_from` 接續上一動作終點；第一個動作預設 [30,76]（筆電內）或 [60,45]（全螢幕） |
| `move_dur` | 游標移動秒數（筆電內預設 1.2，全螢幕預設 0.85） |
| `click` / `click_at` / `click_at_sec` | `click: true` 顯示點擊漣漪；`click_at` 是 0–1 比例，`click_at_sec` 是距 segment 開始的秒數（預設移動完成或 `at + move_dur`） |
| `guide_index` | 高亮第幾個 guide card（0 起算；也可設在 segment 層級當預設） |
| `spot` | 聚光框：`{"coord":"kpis","label":"四大指標"}`（用 `coords.json` 的 key）或 `{"x":15,"y":10,"w":80,"h":12,"label":"...","danger":false}`；`spot_delay` 控制延遲秒數 |
| `danger` | 布林，讓游標／guide card 變紅色警示 |
| `sfx` | 覆蓋自動音效類型（如 `spotlight`、`alert`）；一般不用填，引擎會依動作自動排程 |
| `hide_cursor` | `true` 隱藏游標 |

`coords.json` 由 `scripts/capture_ui.mjs` 量測產生，格式为 `{ "key": {"x":12.3,"y":45.6,"w":20.0,"h":5.0,"cx":22.3,"cy":48.1} }`，全部是畫面寬高的百分比。手動填 `x/y/w/h` 也可，`cx/cy` 是中心點。

## 配音欄位摘要

```json
"voice": {
  "provider": "edge-tts",
  "edge_voice": "zh-TW-HsiaoChenNeural",
  "edge_rate": "-4%",
  "pronunciation_map": {"商行": "商航", "90%": "百分之九十"},
  "pause_same_chapter": 0.65,
  "pause_cross_chapter": 0.90,
  "pause_end": 1.00
}
```

要用 Gemini 3.1 Kore 時加 `"provider": "gemini-google"` 或 `"gemini-fal"`（環境變數）。完整說明見 `references/04-voice-qa.md`。

## 修改流程

1. 改 `clauses` 後，刪掉對應 `work/audio/raw/<id>.wav`（或整個 `work/audio/raw/`）讓它重配；同 id 若長度變了不刪會沿用舊音檔。
2. 只改畫面或動作：重跑 `--steps render` 再 `--steps mix`（很快，不用重配音）。
3. 只改配音或停頓：重跑 `--steps voice`、`render`、`mix`，再看 `work/qa/qa-report.json`。
4. 改截圖：重跑 `capture_ui.mjs`，確認 `coords.json` 的 key 都還在。
