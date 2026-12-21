# AI 動畫提案術 — `ai-proposal-video` 技能包

把一個可操作的網頁系統，做成一支 **1920×1080、30fps、有國語旁白與字幕、含 BGM 與 UI 音效的客戶提案影片**。這是一份標準 Agent Skills 技能包：根目錄的 `SKILL.md` 給 AI 代理讀，`README.md` 給人看。

> 本包對應 `video.opcos.me`「AI 動畫提案術」所附的技能包內容。第三方工具（gflow-cli、BlueMagpie-TTS、Playwright、edge-tts、ffmpeg、Gemini、fal.ai）各有自己的授權、費用與使用條款。

## 快速開始

需求：macOS 或 Linux（Windows 建議用 WSL）；Python ≥ 3.11、[uv](https://docs.astral.sh/uv/)、Node.js ≥ 20、[pnpm](https://pnpm.io/)、ffmpeg / ffprobe。

```bash
# 在此資料夾（含 SKILL.md 的資料夾）執行
bash scripts/setup.sh
```

看到 `RESULT: READY` 後，先跑內建 30 秒可離線示範（已附快取影格與配音，不花 Flow 點數）：

```bash
uv run python engine/run_pipeline.py \
  --spec examples/starter-demo/video-spec.json \
  --out-dir examples/starter-demo/output --mode both
```

完成後輸出在 `examples/starter-demo/output/starter-demo-v1-bgm-sfx.mp4`（完整版）與 `-vo-only.mp4`，QA 報告在 `examples/starter-demo/work/qa/qa-report.json`。

## 用 Muse 或其他 AI 代理安裝

1. 解壓縮 `ai-proposal-video.zip`。zip 內是攤平的內容，`SKILL.md` 直接在解壓出來的資料夾根目錄（不再多包一層 `ai-proposal-video/`）；解壓到的資料夾名稱請命名為 `ai-proposal-video/`。
2. 本機型代理（Claude Code、Codex、OpenCode、Muse Code 等）：把整個解壓後的 `ai-proposal-video/` 資料夾放進代理的 Agent Skills 目錄（常見為 `~/.agents/skills/` 或 `~/.claude/skills/`），或在對話中直接請代理讀取該資料夾的 `SKILL.md`。
3. **Muse 桌面 App 的注意事項**：截至目前的 Muse 官方說明，Muse App 的「Skills」是 Meta 內建能力，**沒有**官方的通用 `SKILL.md` 匯入按鈕。要把本包裝進 Muse 的雲端 VM，請看下一節。
4. 在對話中說「用 ai-proposal-video 幫我把 ___ 做成提案影片」。代理會讀 `SKILL.md` 並依流程安裝依賴、寫 `video-spec.json`、截圖、配音、渲染與驗收。

## 在 Muse 的雲端 VM 安裝（Ubuntu Linux）

Muse 每個帳號有一台雲端 Linux VM（Secure VM），可執行安裝指令與保存 workspace。建議流程：

1. 請 Muse 把 `ai-proposal-video.zip` 上傳到 VM 並解壓縮，放到 `~/workspace/custom-skills/ai-proposal-video/`（這是社群使用的位置，Meta 官方未保證自動載入；若 Muse 沒有自動看到技能，直接請它讀該資料夾的 `SKILL.md` 並照著執行即可）。
2. 請 Muse 在該資料夾執行 `bash scripts/setup.sh`。若 VM 缺少 `uv`、`node`、`pnpm` 或 `ffmpeg`，先請 Muse 用系統套件或官方安裝方式補齊。
3. VM 若已有 Chrome/Chromium，可先執行 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=$(command -v chromium || command -v chromium-browser || command -v google-chrome) bash scripts/setup.sh`，截圖與渲染會直接用該瀏覽器，免下載 Playwright Chromium。
4. 先跑下方的 30 秒離線示範確認 `RESULT: READY` 與 `PIPELINE COMPLETE`。

VM 限制：Linux 環境沒有 Apple Silicon 的 `bluemagpie-mlx`（請用 `edge-tts`、Gemini 或 fal.ai）；gflow 的 Google Flow 登入需要在 VM 內透過瀏覽器完成，可能受 Google 登入驗證影響；本包已在 Muse 雲端 VM 實測（2026-12-17）：環境檢查一次通過，30 秒離線示範完整跑通（29.53 秒、1920×1080、旁白＋BGM＋音效）。第一次安裝仍建議先跑離線示範確認。

## 包了什麼

| 路徑 | 內容 |
|---|---|
| `SKILL.md` | 主入口：四階段 SOP、指令、限制與驗收清單 |
| `engine/` | 主引擎：`01_gflow_broll.py`、`02_voice_ssot.py`、`03_stage_hybrid_c.html`、`04_render.mjs`、`05_mix_and_qa.py`、`run_pipeline.py`、`doctor.py`、`spec_utils.py` |
| `scripts/` | `capture_ui.mjs`（Playwright 截圖＋游標座標）、`audio_mix.py`（3 軌混音與程序化 BGM/SFX）、`gflow-quiet.sh`（gflow 包裝，預設 headless）、`setup.sh`（一次安裝與健檢） |
| `templates/` | `proposal-hybrid-c.json`（90 秒）、`quick-pitch-60s.json`（60 秒）、`capture-plan.example.json` |
| `assets/defaults/` | 內建預設素材：開場圖、筆電綠幕去背圖、旁白頭像 |
| `examples/starter-demo/` | 可離線跑完整的 30 秒範例（含快取 frames 與配音 WAV） |
| `references/` | 6 份深入參考（腳本規格、截圖對位、gflow、配音 QA、混音、疑難排解） |
| `tests/` | 不依賴外部服務的單元測試 |

## 配音怎麼選

在 `video-spec.json` 的 `voice.provider` 選擇，或執行配音時加 `--voice-provider`：

| 方式 | 值 | 需要 | 備註 |
|---|---|---|---|
| 免費 Taiwan 國語 | `edge-tts` | 無 | 預設，免金鑰，適合先試做 |
| Gemini 3.1 預覽版 Kore／Google 官方 | `gemini-google`（或 `gemini-tts` 自動） | `export GEMINI_API_KEY=...` | 免費層每日次數有限；免費層文字聲音可能被 Google 用於改進與人工審閱，不要放機密／個資；上限與費率依 Google 當下條款 |
| Gemini 3.1 預覽版 Kore／fal.ai | `gemini-fal`（或 `gemini-tts` 自動） | `export FAL_KEY=...` | 按量計費，費率依 fal.ai 當下條款 |
| BlueMagpie-TTS 本機 | `bluemagpie-mlx` | Apple Silicon、自行下載安裝 BlueMagpie 模型與套件、`uv sync --extra mlx` | 不內含模型與 BlueMagpie 套件；聲音需有使用權或本人同意 |

`gemini-tts` 會看環境變數自動選：有 `GEMINI_API_KEY`／`GOOGLE_API_KEY` 走 Google 官方，只有 `FAL_KEY` 走 fal.ai。細節見 `references/04-voice-qa.md`。

## AI B-roll 與 Flow 點數

- 不呼叫 Flow 的 0 點數路徑：`work/frames/<shot>/` 已有 frames；或 `still_file` 指向本地圖片（`default:laptop` 為內建去背筆電圖）；或給既有 `video_file` MP4 抽格。
- 要生成 AI B-roll：安裝 `uv tool install gflow-cli`，執行 `bash scripts/gflow-quiet.sh auth login` 用**你自己的 Google Flow 帳號**登入。`scripts/gflow-quiet.sh` 預設 `GFLOW_CLI_BROWSER_VISIBILITY=headless`；若某個流程不支援 headless，可在有桌面環境的機器用 `GFLOW_CLI_BROWSER_VISIBILITY=headed bash scripts/gflow-quiet.sh ...`（或 `export` 後執行引擎）重試。
- `gflow` 生成會消耗你帳號的 Flow 點數；金額與每次生成點數依 gflow-cli 與 Google Flow 當下規則。先用 `uv run python engine/run_pipeline.py --spec <spec> --dry-run` 看點數上限估算，`gflow` 區塊的 `max_credits` 可設上限。
- 站台文案以「一支約 44 Flow 點數」估算，實際以你帳號與模型當下計價為準。

## 目前版本限制

- **只支援 16:9（1920×1080）**，尚未提供 9:16 直式輸出。
- BlueMagpie 需自行安裝外部模型與套件，不在本包內；非 Apple Silicon 不適用。
- AI 生成畫面可能出現多餘手指、亂碼字、品牌錯誤；交付前請依 `SKILL.md` 驗收清單人工檢視關鍵幀與成片。
- 本包不保證任何第三方服務不中斷或價格不變。

## 授權與第三方元件

- 本包內含引擎程式與文件，供購買者依購買條款使用；未經許可請勿再散布或轉售。
- `gflow-cli`、`BlueMagpie-TTS`、`Playwright`、`edge-tts`、`ffmpeg`、Google Gemini API、fal.ai 各自依其原授權與服務條款提供，使用前請確認。
- 使用他人聲音製作配音前，請取得聲音本人的同意；使用品牌 Logo、客戶畫面、肖像前請確認你有權使用。
