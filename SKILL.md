---
name: ai-proposal-video
description: 把產品網頁變成一支 90 秒（或 60 秒）客戶提案示範影片：Playwright 自動截圖與游標座標、逐句 SSOT 配音與字幕、BGM 與音效分軌混音、gflow 生圖生影片 B-roll，最後輸出有 QA 的 MP4。Use when the user asks to make a product demo video / proposal video, 提案影片, 示範影片, 產品導覽影片, 系統展示影片, or wants to turn a web app's screenshots into a narrated demo video.
---

# AI 動畫提案術 — 網頁 → 客戶提案影片

這個技能把一個可操作的網頁系統，變成一支可交付客戶的 **1920×1080、30fps、90 秒（或 60 秒）國語旁白提案影片**。四階段：

1. **對焦腳本**：用 `video-spec.json` 定義品牌、章節、逐字稿 clauses、畫面動作與配音設定。
2. **拍畫面對位**：Playwright 自動登入／操作網頁、截圖，並量測按鈕與區塊座標（百分比）；B-roll 可由內建預設圖、零點數靜態圖、或 gflow 生圖生影片。
3. **配音字幕**：逐句（clause）合成語音、正規化音量、統一 48kHz、清掉尾端雜音、對齊字幕時間軸。
4. **合成驗收**：Playwright 逐幀渲染舞台 HTML、ffmpeg 輸出 H.264/AAC、再加入程序化 BGM 與 UI 音效，產出 QA 報告與關鍵幀。

## 重要限制（先讀）

- 目前只支援 **16:9 / 1920×1080**；v1.0 **沒有** 9:16 直式輸出。
- 使用 AI B-roll（gflow）會消耗 **你自己的 Google Flow 點數**；預設的 `still_file: default:laptop` 與既有 frames/MP4 是 **0 點數**。
- AI 生成圖片／影片可能出錯或不符合品牌，交付前必須人工看過。
- 不要聲稱未實際驗證的結果；每個階段都要看輸出檔與 QA 報告。

## 先決條件與安裝

需要：`uv`、Python ≥ 3.11、`node` ≥ 20、`pnpm`、`ffmpeg`、`ffprobe`。第一次使用時，在此 SKILL.md 所在資料夾（以下稱 `$SKILL_DIR`）執行：

```bash
cd "$SKILL_DIR"
bash scripts/setup.sh
```

`setup.sh` 會跑 `uv sync`、`pnpm install`、`pnpm exec playwright-core install chromium`、最後 `uv run python engine/doctor.py`。看到 `RESULT: READY` 才開始。缺少系統工具時先告訴使用者需要安裝什麼，取得同意後再安裝。

> Muse 雲端 VM（Ubuntu Linux）：Muse App 沒有官方通用 `SKILL.md` 匯入按鈕；請把本資料夾放到 `~/workspace/custom-skills/ai-proposal-video/`，直接請 Muse 讀 `SKILL.md` 並執行 `bash scripts/setup.sh`。VM 若已有 Chrome/Chromium，設定 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 可跳過 Playwright 瀏覽器下載。VM 為 Linux，不支援 Apple Silicon 的 `bluemagpie-mlx`。

選配 AI B-roll：`uv tool install gflow-cli`，再 `bash scripts/gflow-quiet.sh auth login` 登入 Google Flow（需使用者自己的帳號與 Flow 點數）。

## 開始前先問使用者 4 件事

1. 要展示的 **網站位址或可操作的本地開發環境**（以及測試帳號，若需要登入）。
2. 品牌資料：名稱、產品標籤、主色／金色／紙色、旁白頭像圖（預設可用 `assets/defaults/narrator-avatar.jpg`）。
3. 配音方式（見下表）與旁白語氣；若用 Gemini 或 BlueMagpie，先確認環境變數／模型已備妥。
4. 長度（90 秒用 `templates/proposal-hybrid-c.json`，60 秒用 `templates/quick-pitch-60s.json`）與是否允許使用 Flow 點數生成 B-roll。

| 配音方式 | `voice.provider` | 準備 | 備註 |
|---|---|---|---|
| 免費 Taiwan 國語（預設） | `edge-tts` | 不用金鑰 | 零設定，適合先試做 |
| Gemini 3.1 預覽版 Kore／Google 官方 | `gemini-google`（或 `gemini-tts` 自動選） | `GEMINI_API_KEY` 或 `GOOGLE_API_KEY` | 免費層每日次數有限；免費層資料可能被用於改進，勿放機密 |
| Gemini 3.1 預覽版 Kore／fal.ai | `gemini-fal`（或 `gemini-tts` 自動選） | `FAL_KEY` | 按量計費 |
| BlueMagpie-TTS（Apple Silicon 本機） | `bluemagpie-mlx` | 自行下載安裝 BlueMagpie 模型與套件，`uv sync --extra mlx` | 需 `anchor_wav` 與 `anchor_text`；聲音授權自行確認 |

## 專案工作流程

所有指令都在 `$SKILL_DIR` 執行，專案放 `projects/<slug>/`：

```bash
# 1) 建立專案與腳本
mkdir -p projects/<slug>/assets/screens
cp templates/proposal-hybrid-c.json projects/<slug>/video-spec.json
# 編輯 projects/<slug>/video-spec.json：品牌、逐字稿 clauses、動作、章節、voice
# 旁白頭像與預設素材可用 ../../assets/defaults/... 相對路徑

# 2) 用 Playwright 拍截圖 + 量游標座標（先準備好可存取的網址；詳細格式見參考檔）
#    把 templates/capture-plan.example.json 複製成 projects/<slug>/capture-plan.json 並改 URL/動作
node scripts/capture_ui.mjs --plan projects/<slug>/capture-plan.json

# 3) 先試跑並確認規格與 Flow 點數估算（不生成、不配音）
uv run python engine/run_pipeline.py --spec projects/<slug>/video-spec.json --dry-run

# 4) 產生/重用 B-roll frames（沒有 frames 且 gflow 可用時才呼叫 Flow）
uv run python engine/run_pipeline.py --spec projects/<slug>/video-spec.json --steps broll

# 5) 配音＋字幕時間軸（要換配音方式可加 --voice-provider，或寫在 spec.voice.provider）
uv run python engine/run_pipeline.py --spec projects/<slug>/video-spec.json --steps voice

# 6) 逐幀渲染無聲有旁白母帶 -> work/raw-video.mp4
uv run python engine/run_pipeline.py --spec projects/<slug>/video-spec.json --steps render

# 7) 加 BGM／音效、輸出兩種版本與 QA 報告
uv run python engine/run_pipeline.py --spec projects/<slug>/video-spec.json --steps mix --out-dir projects/<slug>/out --mode both
```

也可以一次跑完：`uv run python engine/run_pipeline.py --spec projects/<slug>/video-spec.json --out-dir projects/<slug>/out --mode both`。

### 輸出位置

- `work/frames/...`：B-roll 影格（開場與筆電畫面）
- `work/broll-manifest.json`：B-roll manifest 與量到的筆電螢幕 slot
- `work/audio/raw/`：逐句配音原檔（重用快取；刪掉該句或整個資料夾可重配）
- `work/audio/clean/`、`voiceover-full.wav`、`timeline.json`
- `work/raw-video.mp4`：渲染母帶
- `work/qa/qa-report.json`、`work/qa/qa-*.jpg`：QA 報告與 6 張關鍵幀
- `projects/<slug>/out/<slug>-<version>-vo-only.mp4`（只有旁白）與 `-bgm-sfx.mp4`（完整版）

## 驗收檢查（交付前必做）

1. `uv run python engine/run_pipeline.py ... --dry-run` 通過，spec 合法且沒有 SSOT 字幕不一致。
2. `work/audio/timeline.json` 有 `"ssot_verified": true`、`"gate5_verified": true`；旁白與字幕 clauses 完全一致。
3. `work/qa/qa-report.json` 的 `deliverables` 顯示影像 1920×1080 / 30fps、音訊 48000Hz 立體聲、檔案大小非 0、音量無削波。
4. 實際打開 6 張 `work/qa/qa-*.jpg` 與完整版 MP4，確認畫面沒有黑幀、破字、錯位游標、消失的螢幕或空白字幕；有問題就修 spec 後重跑受影響階段（`render` / `mix`）。
5. 向使用者報告時附上：輸出絕對路徑、版本、時長、QA 摘要、任何未完成或需人工判斷之處。不要只說「build 通過」。

## 示範專案（可離線驗證安裝）

套件附一個 30 秒 `Acme CRM` 範例，已快取 B-roll frames 與五句配音 WAV，不呼叫 gflow、不連網配音：

```bash
uv run python engine/run_pipeline.py --spec examples/starter-demo/video-spec.json --out-dir examples/starter-demo/output --mode both
```

跑完看 `examples/starter-demo/work/qa/qa-report.json` 與 `examples/starter-demo/output/`。

## 引擎測試

```bash
uv run python tests/test_engine_unit.py
uv run python tests/test_package_unit.py
```

## 深入參考（需要時讀取）

- `references/01-script-and-spec.md`：`video-spec.json` 完整欄位、章節型別、SSOT clauses、動作與座標、範本用法。
- `references/02-capture-and-render.md`：`capture_ui.mjs` 計畫格式、action 類型、座標規則、舞台渲染與自訂。
- `references/03-gflow-broll.md`：gflow-cli 安裝與登入、headless、Flow 點數、B-roll 素材策略與去背注意事項。
- `references/04-voice-qa.md`：三種配音 provider 設定、Gemini 3.1 Kore、fal.ai、BlueMagpie、快取與 QA gate。
- `references/05-audio-mix.md`：音訊模式、BGM/SFX 參數、輸出與 QA 欄位。
- `references/06-install-and-troubleshoot.md`：安裝、環境檢查、常見錯誤排除、跨平台注意事項。
- `templates/capture-plan.example.json`：Playwright 截圖＋座標量測範例。
