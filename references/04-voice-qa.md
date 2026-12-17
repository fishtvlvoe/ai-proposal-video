# 04 — 配音 provider 與 5 關 QA

`engine/02_voice_ssot.py` 把 `video-spec.json` 的所有 `clauses` 逐句合成、清潔、串接成 `work/audio/voiceover-full.wav` 與 `work/audio/timeline.json`。切換方式：改 `voice.provider`，或執行時加 `--voice-provider <名稱>` 覆蓋（不改 spec）。

## 三種配音方式

| `voice.provider` | 平台 | 需要 | 說明 |
|---|---|---|---|
| `edge-tts`（預設） | macOS／Windows／Linux | 無金鑰 | 免費微軟 Edge 台灣國語語音，預設 `zh-TW-HsiaoChenNeural`、語速 `-4%`；適合先試做與離線示範 |
| `gemini-tts` / `gemini-google` / `gemini-fal` | 跨平台，需網路 | `GEMINI_API_KEY` 或 `GOOGLE_API_KEY`（Google 官方）；或 `FAL_KEY`（fal.ai） | Gemini 3.1 Flash TTS Preview，預設聲音 `Kore`。`gemini-tts` 會自動選：有 Google key 走官方，只有 `FAL_KEY` 走 fal；也可用 `voice.gemini_transport: "google"|"fal"` 強制指定 |
| `bluemagpie-mlx` | Apple Silicon Mac 本機 | 自行安裝 BlueMagpie 模型與 `bluemagpie` 套件、`uv sync --extra mlx` | 本地台灣國語 TTS，需 `anchor_wav` 參考音檔＋`anchor_text` 逐字稿；不內含模型權重 |

### 1. `edge-tts`（免金鑰）

```json
"voice": {
  "provider": "edge-tts",
  "edge_voice": "zh-TW-HsiaoChenNeural",
  "edge_rate": "-4%",
  "edge_pitch": "+0Hz",
  "pronunciation_map": {"商行": "商航", "90%": "百分之九十"}
}
```

### 2. Gemini 3.1 Flash TTS Preview（Kore）

```json
"voice": {
  "provider": "gemini-google",
  "gemini_model": "gemini-3.1-flash-tts-preview",
  "gemini_voice": "Kore",
  "gemini_style": "用自然親切的台灣國語商務簡報語氣平穩朗讀",
  "pronunciation_map": {"商行": "商航"}
}
```

- Google 官方：先 `export GEMINI_API_KEY="..."`（或 `GOOGLE_API_KEY`）。腳本呼叫 `https://generativelanguage.googleapis.com/v1beta/interactions`，header `x-goog-api-key`。
- fal.ai：先 `export FAL_KEY="..."`，設定 `"provider": "gemini-fal"`。腳本呼叫 `https://fal.run/fal-ai/gemini-3.1-flash-tts`，回傳 `audio.url` 再下載 WAV。fal 這條路**不送語氣提示**（`gemini_style` 會被忽略，避免部分台詞觸發內容過濾 422），只送 plain prompt 與 `voice`。
- 金鑰只放環境變數，不要寫進 spec、計畫檔或版本控制；用完可 `unset`。
- Google 官方免費層每日有次數上限（目前約每天 10 次，一句算一次，實際依 Google 當下條款與你的專案層級）；免費層的文字與聲音可能被 Google 用於改進服務與人工審閱，**不要放機密、個資或未授權內容**。付費層與 fal.ai 按量計費，費用依平台當下費率。
- 429/500/502/503/504 會自動等待重試最多 3 次（20s、40s）；仍失敗會顯示 HTTP 訊息與提示。若看到 429 請等每日額度重置或改用其他 provider。
- 想省成本可先用 `edge-tts` 走完腳本與畫面，定稿後只重配 Gemini：刪除 `work/audio/raw/*.wav` 再跑 `--steps voice --voice-provider gemini-google`。

### 3. BlueMagpie-TTS（本機、Apple Silicon）

BlueMagpie-TTS 是獨立開源專案，**本包不含模型權重與 `bluemagpie` 套件**。使用步驟：

1. 依 OpenFormosa／BlueMagpie-TTS 官方說明，在 Apple Silicon Mac 上自行下載模型並安裝其 Python 套件（使 `import bluemagpie` 可用），或依其文件建立對應環境。
2. 在本包執行 `uv sync --extra mlx` 安裝 `librosa`、`huggingface-hub`、`transformers`（若你想把 BlueMagpie 套件裝在本包 venv，請依其官方安裝方式加入同一個 `.venv`）。
3. 準備自己的參考音檔 `assets/anchor.wav` 與逐字稿 `anchor_text`，以及 spec：

```json
"voice": {
  "provider": "bluemagpie-mlx",
  "anchor_wav": "assets/anchor.wav",
  "anchor_text": "你好，這是一段參考音檔的逐字稿。",
  "f0_min_third": 160.0,
  "f0_med_lo": 185.0,
  "f0_med_hi": 265.0,
  "target_cps": 3.8,
  "cfg_value": 2.8
}
```

- 引擎會用 `snapshot_download("OpenFormosa/BlueMagpie-TTS")` 取得模型、載入 `BlueMagpieModel` + `BlueMagpieMLX`，逐 clause 最多重試 3 次，檢查 F0、語速與（若設定 `BLUEMAGPIE_TTS_DIR` 且其 `scripts/audio_artifact_gate.py` 存在）破音分數。
- 參考音檔請使用你本人或已取得同意的聲音；模型授權與商用範圍依 BlueMagpie-TTS 官方授權為準。
- 非 Apple Silicon 或無法安裝時，請改用 `edge-tts` 或 Gemini。

## 發音、停頓與快取

- `voice.pronunciation_map`：字幕照漢字/數字，TTS 前做無損替換，最長 key 優先；例：`"商行":"商航"`、`"90%":"百分之九十"`、`"30 天":"三十天"`。改字幕不要改這裡的 key 規則。
- 停頓：`lead_in_sec`（開頭預設 0.55）、`pause_same_chapter`（預設 0.65）、`pause_cross_chapter`（0.90）、`pause_end`（1.00）。clause 之間固定 0.28 秒。
- 快取：`work/audio/raw/<segment-id>.wav` 存在就重用（即使你改了 provider！）。要換聲音/改 clauses 時，刪除該 segment 的 raw wav，或 `rm -rf work/audio/raw` 全部重配。
- `reuse_wav_dir`（`voice` 選填）可指定其他快取資料夾（相對於專案或絕對路徑），方便跨專案共用已配好的音檔。

## 5 關 QA 是什麼

| Gate | 內容 | 在哪裡檢查 |
|---|---|---|
| 1. SSOT 逐字稿 | 每個 segment 的 `clauses` 串起來就是字幕；`validate_spec` 禁止手動 `subtitle` 不同 | spec 驗證與 timeline 硬檢查 |
| 2. 逐句合成＋發音表 | 每句 clause 分開合成，`pronunciation_map` 無損轉換 | `02_voice_ssot.py` |
| 3. 音量／峰值 | `normalize_rms` 目標 RMS 0.095、峰值上限 0.90 | 配音階段 |
| 4. 時間軸與字幕同步 | 以實際音檔 duration 累加起始時間，寫出 `timeline.json`：`segments`、`sub_cues`、`envelope`、`ssot_verified`、`gate5_verified`；渲染前再 assert | `timeline.json` 與 `04_render.mjs` |
| 5. 尾端假音清除 | `gate5_clean_segment` 移除「靜音谷 ≥240ms 後的 ≤360ms 孤立尾音」、前置 60ms、8ms 防爆音斜坡、尾端 100ms 乾淨收尾 | `gate5_verified`、`gate5_blips_trimmed` |

想單獨跑配音：

```bash
uv run python engine/02_voice_ssot.py --spec projects/<slug>/video-spec.json
uv run python engine/02_voice_ssot.py --spec projects/<slug>/video-spec.json --voice-provider edge-tts
```

跑完請看終端是否出現 `[VOICE DONE]` 與 `ssot_verified=true`、`gate5_verified=true`；若 Gate 5 有修剪會顯示 `TRIMMED_BLIP` 數量（屬正常修正）。
