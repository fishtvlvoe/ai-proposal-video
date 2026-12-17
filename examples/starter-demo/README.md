# Starter Demo（可離線跑的 30 秒範例）

這個範例已快取：
- B-roll frames：`work/frames/opening_shot/f_0001.jpg`、`work/frames/laptop_shot/f_0001.jpg`
- 五句配音：`work/audio/raw/d01.wav` 到 `d05.wav`（`edge-tts` 台灣國語，已正規化）

因此第一次安裝後可直接跑完整流程，不消耗 Flow 點數、不呼叫配音網路服務：

```bash
uv run python engine/run_pipeline.py \
  --spec examples/starter-demo/video-spec.json \
  --out-dir examples/starter-demo/output \
  --mode both \
  --version-tag v1
```

輸出：
- `output/starter-demo-v1-vo-only.mp4`（只有旁白）
- `output/starter-demo-v1-bgm-sfx.mp4`（旁白＋程序化 BGM＋UI 音效）
- `work/qa/qa-report.json`、`work/qa/qa-*.jpg`
- `work/audio/timeline.json`（字幕與配音時間軸）、`work/raw-video.mp4`

想看不同配音方式時，可把 `voice.provider` 改成 `gemini-google`／`gemini-fal`，並先刪除 `work/audio/raw/*.wav` 讓它重新合成。
