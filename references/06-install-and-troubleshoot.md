# 06 — 安裝、環境檢查與疑難排解

## 系統需求

- macOS（建議 Apple Silicon；BlueMagpie 僅 Apple Silicon）或 Linux；Windows 請在 WSL / Git Bash 類環境執行 shell 腳本（`scripts/setup.sh`、`scripts/gflow-quiet.sh` 是 bash）。
- Python ≥ 3.11 與 `uv`（https://docs.astral.sh/uv/）。
- Node.js ≥ 20、`pnpm`（`npm install -g pnpm` 或 corepack）。
- `ffmpeg` 與 `ffprobe`（macOS：`brew install ffmpeg`；Ubuntu/Debian：`sudo apt install ffmpeg`）。
- 磁碟：`.venv`、`node_modules` 與 Playwright Chromium 約數百 MB；不需預先下載 AI 模型（除非自選 BlueMagpie）。
- 選配：`gflow-cli`（`uv tool install gflow-cli`）需 Google Flow 帳號；Gemini 金鑰、fal.ai 金鑰依所選配音方式。

## 一鍵安裝與健檢

```bash
cd "$SKILL_DIR"
bash scripts/setup.sh
```

它會檢查 `uv`、`node`、`pnpm`、`ffmpeg`、`ffprobe`，再依序 `uv sync`、`pnpm install`、`pnpm exec playwright-core install chromium`，最後執行：

```bash
uv run python engine/doctor.py
```

`doctor.py` 會逐項顯示 `PASS/FAIL/OPT`：必要為 `ffmpeg`、`ffprobe`、`node`、`pnpm`、`numpy`、`scipy`、`soundfile`、`playwright-core` 與 Chromium 可啟動；`edge_tts` 與 `gflow` 是選配（`OPT`）。只有全部必要項 PASS 才顯示 `RESULT: READY`。

## 第一次驗證（不花任何點數）

```bash
uv run python tests/test_engine_unit.py
uv run python tests/test_package_unit.py
uv run python engine/run_pipeline.py \
  --spec examples/starter-demo/video-spec.json \
  --out-dir examples/starter-demo/output --mode both
```

`starter-demo` 已附快取的 frames 與五句配音 WAV，所以不需網路、不需 gflow。跑完應產出 `examples/starter-demo/output/starter-demo-v1-vo-only.mp4` 與 `starter-demo-v1-bgm-sfx.mp4`，以及 `examples/starter-demo/work/qa/qa-report.json`。

## 常見錯誤與處理

| 症狀 | 原因與解法 |
|---|---|
| `setup.sh`: `MISSING: uv/node/pnpm/ffmpeg` | 依訊息安裝缺少工具後重跑；Node 用 20 LTS 以上，pnpm 用 `npm install -g pnpm`。 |
| `doctor.py`: `playwright-core missing` 或 `chromium launchable` FAIL | 在技能根目錄跑 `pnpm install`（產生 `node_modules`）與 `pnpm exec playwright-core install chromium`。 |
| `04_render.mjs`: `Cannot find package 'playwright-core'` | 同上；請從技能根目錄執行，不要搬到別的目錄而失去 `node_modules`。 |
| `capture_ui.mjs`: `Unknown capture action type` / selector timeout | 對照 `references/02-capture-and-render.md` 修正 action 名稱與 selector；先用 `--headed` 看頁面實際 DOM；網站需要登入或 dev server 沒開時先處理。 |
| `validate_spec`: SSOT violation / duplicate segment id | 移除手動 `subtitle`（只留 `clauses`），或把重複的 segment `id` 改成唯一。 |
| `SSOT mismatch` / `timeline.json missing` | 代表尚未跑過 `--steps voice`，或 `timeline.json` 與 spec 不一致；重跑 `--steps voice,render,mix`。 |
| 改了 clauses 但影片聲音/字幕沒變 | 配音快取仍在：刪除對應 `work/audio/raw/<id>.wav` 或整個 `work/audio/raw/`，重跑 `voice`、`render`、`mix`。 |
| `gflow not found in PATH` | 安裝 `uv tool install gflow-cli`，確認 `which gflow`；或用 `GFLOW_BIN=/path/to/gflow`。 |
| gflow headless 失敗、卡住或報 UI 不支援 | 這是部分 gflow 流程的已知限制；在桌面環境設 `GFLOW_CLI_BROWSER_VISIBILITY=headed` 重試（包裝器會啟動 macOS 視窗隱藏 watcher）。若仍失敗，直接把素材換成零點數靜態圖或先自行用 gflow CLI 產生 MP4 放 `work/gflow/<shot>.mp4`。 |
| gflow 回 `PUBLIC_ERROR_AUDIO_FILTERED` | prompt 含負面字（如 no music/silent/speech）。引擎已改成正面描述；若你自訂 prompt 請移除 negative terms，改成 `calm quiet room ambience, natural soft room tone`。 |
| gflow 額度不足或 429 | 換成零點數素材路徑，或等額度重置；本包不會替你購買點數。 |
| `TTS needs GEMINI_API_KEY...` | `export GEMINI_API_KEY=...` 或 `export FAL_KEY=...`（依 provider）；或改用 `--voice-provider edge-tts` / 寫在 spec。 |
| Gemini `TTS HTTP 429` | 免費層每日/每分鐘上限或配額用完；等重置或改用 fal.ai / BlueMagpie / edge-tts。 |
| fal.ai `HTTP 422` | 通常是內容過濾或參數問題；引擎已不送 style 給 fal，若仍 422 請改短句子、移除敏感詞，或換 provider。 |
| ffmpeg 失敗：找不到音訊/視訊流 | 確認 `work/audio/voiceover-full.wav` 與 `work/raw-video.mp4` 存在且非 0；先跑 `--steps voice,render` 再 `mix`。 |
| 字型或中文字變成方框 | 舞台使用系統字型；macOS 內建 PingFang TC。Linux 請安裝 Noto Sans CJK TC（`fonts-noto-cjk`）等繁體中文字型後重跑 render。 |
| Windows 路徑或 shell 錯誤 | 在 WSL 或 Git Bash 執行；`gflow-quiet.sh` 的 macOS watcher 在非 macOS 會直接 passthrough。 |
| 想完全清掉重建 | 刪 `projects/<slug>/work/`（保留 `assets/`、`video-spec.json`、`capture-plan.json`），但注意 frames 與配音快取會被重生成（可能重花 Flow 點數與 TTS 額度）。 |

## 目錄與版本檢查

- `gflow --version`、`node --version`、`pnpm --version`、`uv --version`、`ffmpeg -version` 可確認環境。
- 本包版本標示在 `package.json`（`ai-proposal-video` 1.0.0）與 `pyproject.toml`；`SKILL.md` 的 frontmatter `name` 為 `ai-proposal-video`。
- 若把技能夾放到代理的 skills 目錄，確保整個資料夾一起搬（`engine/`、`scripts/`、`templates/`、`assets/`、`references/`、`examples/`、`tests/` 與 lock 檔），不要只複製 `SKILL.md`。