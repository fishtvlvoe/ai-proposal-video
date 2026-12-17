# 05 — BGM／音效混音與最終 QA

`engine/05_mix_and_qa.py` 讀 `video-spec.json` 與 `work/audio/timeline.json`，依畫面動作自動排出 `work/audio/sfx-events.json`，呼叫 `scripts/audio_mix.py` 把 48kHz 立體聲 BGM、UI 音效與旁白混進 `work/raw-video.mp4`（影像用 `-c:v copy` 無損複製，所以重混很快），最後跑 ffprobe/volumedetect 並抽 6 張 QA 關鍵幀。

## 一步完成混音＋QA

```bash
uv run python engine/run_pipeline.py \
  --spec projects/<slug>/video-spec.json \
  --steps mix \
  --out-dir projects/<slug>/out \
  --mode both \
  --version-tag v1
```

`--mode` 可覆蓋 spec 的 `audio.mode`：

| `mode` | 輸出檔名 | 內容 |
|---|---|---|
| `both`（預設） | `<prefix>-vo-only.mp4`、`<prefix>-bgm-sfx.mp4` | 同時產出只有旁白版與完整版，適合比對與交付 |
| `full` | `<prefix>-bgm-sfx.mp4` | 旁白＋BGM＋音效 |
| `vo-only` | `<prefix>-vo-only.mp4` | 只有乾淨旁白（字幕已在畫面） |
| `vo-bgm` | `<prefix>-bgm.mp4` | 旁白＋BGM |
| `vo-sfx` | `<prefix>-sfx.mp4` | 旁白＋音效 |

`<prefix>` = `<out-dir>/<project_slug>-<version_tag>`。`version_tag` 可用 spec 的 `version_tag` 或 CLI `--version-tag` 指定。

## spec 的 `audio` 區塊

```json
"audio": {
  "mode": "both",
  "bgm": "auto",
  "bgm_idle_db": -18.5,
  "bgm_duck_db": -7.0,
  "sfx_density": "standard",
  "sfx_gain_db": -9.5
}
```

- `bgm`：`"auto"` 用內建程序化無版權 Lo-Fi / Rhodes 風格配樂（約 78 BPM，48kHz 立體聲，無需外部素材）；也可填自訂音訊路徑（相對於 spec 資料夾），例如 `assets/bgm.mp3`。使用自訂 BGM 請確認授權。
- `bgm_idle_db`：BGM 在旁白停頓處相對旁白的音量（dB，預設 -18.5，越小越安靜）。
- `bgm_duck_db`：旁白說話時 BGM 再壓低的衰減量（dB，預設 -7.0）。
- `sfx_density`：`standard`、`minimal`、`off`。
- `sfx_gain_db`：UI 音效整體相對旁白的增益（dB，預設 -9.5，短片建議不要調太高）。

## 自動音效是怎麼排的

`spec_utils.build_sfx_events(spec, timeline)` 會依章節與 `actions` 產生事件：開場痛點卡片與結尾 chips 的 `pop`、章節進場／鏡頭拉近拉遠的 `whoosh`、點擊動作的 `click`、`spot` 聚光框的 `spotlight`、`danger` 或 `sfx: "alert"` 的 `alert`、結尾 CTA 的 `chime`。音效為程序化合成，無版權問題，不需要外部音效檔。

想調整某動作音效可在 action 設 `"sfx": "spotlight"` 等；要完全關閉用 `"sfx_density": "off"`。

## 單獨使用 `scripts/audio_mix.py`

通常不用直接呼叫，但想微調時：

```bash
uv run python scripts/audio_mix.py \
  --in-video projects/<slug>/work/raw-video.mp4 \
  --in-vo projects/<slug>/work/audio/voiceover-full.wav \
  --out-prefix projects/<slug>/out/my-version \
  --mode both \
  --bgm auto \
  --sfx-events projects/<slug>/work/audio/sfx-events.json \
  --save-stems-dir projects/<slug>/work/audio/mix_stems
```

完整參數：`uv run python scripts/audio_mix.py --help`。它會用 `ffmpeg -c:v copy` 複製影像流，因此不會重新壓縮畫質。

## QA 產物與怎麼看

跑完 `mix` 後看：

- `work/qa/qa-report.json`：包含 `ssot_verified`、`gate5_verified`、`gate5_blips_trimmed`、`sfx_event_count`、`deliverables[]`（每個輸出檔的 `size_mb`、`duration_s`、`video` 編解碼/解析度/fps、`audio` 取樣率聲道、`volume` 的 `mean_db`/`max_db`）與 `keyframes[]`。
- `work/qa/qa-*.jpg`：6 張代表性關鍵幀（opening、pain、laptop、mid_a、mid_b、closing）。
- `work/audio/mix_stems/`：混音分軌（VO／BGM／SFX 等），方便排查誰太大聲。
- `work/audio/sfx-events.json`：這支影片實際排入的音效事件與時間點。

驗收門檻（交付前逐項確認）：

1. `ssot_verified` 與 `gate5_verified` 都是 `true`。
2. `deliverables` 的 `duration_s` 與旁白 timeline 相符（差距 < 0.1 秒）、影像為 `1920x1080` `30/1`（或 30fps）、音訊 `48000Hz 2ch`、`size_mb` 非 0。
3. `mean_db` 約在 -22 到 -12 dB 之間、`max_db` 不超過 0 dB（若削波要調低 BGM/SFX 或重配）。
4. 打開 6 張關鍵幀與完整版 MP4：沒有黑畫面、截圖缺失、游標錯位、字幕空白或 `NaN`、章節順序錯誤。
5. 最終交付兩個檔案路徑（`-vo-only.mp4` 與 `-bgm-sfx.mp4`）或依客戶需求挑一個，並說明哪個是完整版。

> 若只想快速改文案或音效，不必重新渲染與配音：改 spec 後 `--steps mix` 即可（前提是 `timeline.json` 與畫面變動不影響 segment 時長；改 clauses 就必須重跑 voice 與 render）。
