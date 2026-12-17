# 03 — gflow AI B-roll 與 Flow 點數

`gflow-cli` 是選配：沒有它也能做完整影片（用本地圖片、既有 frames 或範例快取）。要生成 AI 開場圖／影片或 AI 筆電場景時才需要。

## 安裝與登入

```bash
uv tool install gflow-cli
bash scripts/gflow-quiet.sh auth login
```

- 使用**你自己的 Google Flow 帳號**登入；登入流程會開可見瀏覽器（`auth login` 不套 headless）。
- `bash scripts/gflow-quiet.sh auth status` 可檢查登入狀態（依 gflow 版本子命令為準；可用 `gflow --help` 查）。
- `scripts/gflow-quiet.sh` 是包裝器：除 `auth login` 外，預設設定 `GFLOW_CLI_BROWSER_VISIBILITY=headless`，避免搶桌面焦點；macOS 上 headed 模式會用背景 watcher 隱藏 gflow 專屬 Chrome 視窗。
- 若某個 gflow UI 流程不支援 headless（不同版本支援程度不同，例如角色建立或部分參數組合），先在有桌面環境的機器用可見模式重試：
  ```bash
  GFLOW_CLI_BROWSER_VISIBILITY=headed \
    bash scripts/gflow-quiet.sh video i2v ... --browser-visibility headed
  ```
  或在執行引擎前 `export GFLOW_CLI_BROWSER_VISIBILITY=headed`。若 headless 模式回報語意錯誤，請讀取 gflow 錯誤訊息調整，不要假裝成功。
- `gflow` 不在 PATH 時可用 `GFLOW_BIN=/path/to/gflow` 指定。

## 引擎裡的 B-roll 決策順序（`engine/01_gflow_broll.py`）

對每個 shot（`opening_shot`、`laptop_shot`）依序：

1. `frames_dir`（預設 `work/frames/<shot>/`）已有 `.jpg` → **重用，0 點數**。
2. 指定或預設 `video_file` MP4 存在 → 抽 30fps 1920×1080 影格，0 點數。
3. `still_file`（如 `../../assets/defaults/office-opening.jpg` 或 `"default:laptop"`）存在，且**沒有** `video_prompt` → 轉成 1920×1080 靜態單幀（0 點數、0 Flow）。
4. 否則需要 `still_prompt` 與 `video_prompt` → 呼叫 gflow：
   - 若 still 檔不存在：`gflow image t2i <still_prompt> --model nano-pro --aspect 16:9 -n 1 --out-file ...`
   - `gflow video i2v --initial-frame <still> <positive prompt> --model <model> --aspect 16:9 --max-credits <max_credits> --out-file <mp4>`
   - 抽 30fps 影格到 `frames_dir`。

`--dry-run` 會驗證 spec、列出每個 shot 是否需要生成與 `max_credits` 上限，但**不呼叫 gflow**、不產生檔案。

### `gflow` 區塊範例

零點數（預設）：
```json
"gflow": {
  "opening_shot": { "still_file": "../../assets/defaults/office-opening.jpg" },
  "laptop_shot": {
    "still_file": "default:laptop",
    "screen_slot": { "left": 583, "top": 296, "width": 754, "height": 472 }
  }
}
```

要 AI 生成（會花 Flow 點數）：
```json
"gflow": {
  "flow_project_id": "optional-flow-project-id",
  "opening_shot": {
    "still_prompt": "modern sunlit office desk with notebook and coffee, calm professional mood, editorial photography, 16:9",
    "video_prompt": "slow gentle camera push in over the desk, soft morning light, calm quiet room ambience",
    "model": "veo-lite",
    "max_credits": 20
  },
  "laptop_shot": {
    "still_prompt": "minimal desk with laptop centered, laptop screen is solid matte dark green for screen replacement, static front view, soft studio light, 16:9",
    "video_prompt": "locked-off static camera, laptop stays completely still, calm quiet room ambience",
    "model": "veo-lite",
    "max_credits": 20
  }
}
```

- `still_file` 與 `video_prompt` 可搭配：若 local still 路徑存在且同時有 `video_prompt`，會用該 still 當 i2v 初始影格生成影片（注意：`default:laptop` 只適合作靜態去背底圖，若拿它生成影片可能產生筆電晃動或綠幕不穩，建議自備/生成專用 still）。
- `video_prompt` 請用**正面描述**（例如 `calm quiet room ambience, natural soft room tone`）。引擎會避免加入 `no music`、`silent` 等負面字，因為 gflow 音訊過濾器會拒絕這類負面提示（`PUBLIC_ERROR_AUDIO_FILTERED`）。影片音軌不會進入最終成片，只取影格。
- `model` 與可選秒數/解析度依 gflow 版本：引擎目前呼叫 `video i2v --model <model> --aspect 16:9 --max-credits <max_credits>`；想指定 `--duration`/`--resolution` 可直接用 `bash scripts/gflow-quiet.sh video i2v ...` 先確認 gflow 支援的選項（`gflow video i2v --help`），再把產生的 MP4 放到 `work/gflow/<shot>.mp4` 或抽好 frames 放 `frames_dir` 走 0 點數路徑。
- `max_credits` 是傳給 gflow 的單次生成上限；將 `max_credits` 設低一點可避免意外高點數。實際每次消耗多少點數依你的 Flow 方案、模型、秒數與 gflow/Google 當下規則，站台文案的「約 44 點」只是估算，**請先 dry-run 與查看 gflow 當下回傳**。

## 筆電綠幕去背與自動量測

`laptop_shot` 的用途是讓舞台把真實 UI 截圖嵌進筆電螢幕。

- 內建 `default:laptop` 是 1920×1080、螢幕區域為純深綠色的靜態圖；引擎會用 `measure_green_screen_slot()` 偵測 start/mid/end 影格中「偏暗且綠色較高的矩形」，取中位數並向外擴 1px，要求 start↔end 漂移 ≤ 2px（有漂移表示鏡頭在動，不適合嵌定點截圖）。
- 自製背景圖／AI 生成圖要讓螢幕區是**均勻的深色綠幕**（例如 RGB 約 dark green #1c3a2e 附近、不要有反光/文字/漸層），鏡頭固定。若不確定量測值，可直接在 spec 的 `gflow.laptop_shot.screen_slot` 填 `{left, top, width, height}`（1920×1080 像素），會優先使用 spec 值。
- `still_file` 靜態路徑在沒有 `video_prompt` 時直接縮放裁切為 1920×1080 單幀，不經過綠幕量測也能運作（但如果圖中螢幕位置不是預設 583/296/754/472，就要自己填 `screen_slot`）。
- 生成的影格在 `work/frames/<shot>/f_0001.jpg...`，要重生成可刪除該資料夾（會重新呼叫 gflow、重新花點數）。

## 什麼時候不要用 AI B-roll

- 客戶系統的關鍵畫面一定要用真實 Playwright 截圖，不要讓 AI 生成 UI（會出現亂碼與不存在的按鈕）。
- B-roll 只用於開場氛圍與筆電外觀。若時間／點數有限，全程走 `default:laptop` + `office-opening.jpg` + 真實截圖，就能做出完整提案片。
