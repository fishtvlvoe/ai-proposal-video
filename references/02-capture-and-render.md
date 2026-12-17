# 02 — Playwright 截圖、游標座標與舞台渲染

## `scripts/capture_ui.mjs`

這個工具用 `playwright-core` 的 Chromium，在同一個瀏覽器 context 裡依計畫操作網頁、截圖，並把指定元素的位置量成相對於截圖的百分比座標，寫入 `coords.json`（會與既有 key 合併，不覆蓋其他 key）。

### 計畫檔（`--plan`）

把 `templates/capture-plan.example.json` 複製到專案目錄並修改。範例：

```json
{
  "base_url": "http://localhost:3000",
  "viewport": { "width": 1440, "height": 900 },
  "output_dir": "assets/screens",
  "coords_file": "assets/screens/coords.json",
  "shots": [
    {
      "name": "01-login-empty",
      "url": "/login",
      "wait_for": { "selector": "input[name=email]" },
      "actions": [{ "type": "wait", "ms": 300 }],
      "coords": {
        "login_user": { "selector": "input[name=email]" },
        "login_btn": { "selector": "button[type=submit]" }
      }
    },
    {
      "name": "02-dashboard",
      "actions": [
        { "type": "fill", "selector": "input[name=email]", "value": "demo@example.com" },
        { "type": "fill", "selector": "input[name=password]", "value": "demo" },
        { "type": "click", "selector": "button[type=submit]" },
        { "type": "wait_for", "selector": ".dashboard", "timeout": 15000 },
        { "type": "wait", "ms": 500 }
      ],
      "coords": {
        "kpis": { "selector": ".kpi-row" },
        "alert_row": { "selector": ".alert-row", "dy": 4 }
      }
    }
  ]
}
```

- `base_url`：網站根網址；shot 的 `url` 是相對路徑時會接在後面，也可寫完整 `http(s)://`、`file://` 或 `data:`。
- `viewport`：預設 1440×900；可被 CLI `--width/--height` 覆蓋，或單一 shot 用 `shot.viewport` 覆蓋。
- `output_dir`、`coords_file`：相對計畫檔所在資料夾；`.png` 檔名是 `shot.file` 或 `<shot.name>.png`。請用 `01-...` 這種數字前綴，渲染器才能用 `"screen": "01"` 對應。
- `wait_for`：selector 字串、`{selector, state, timeout}` 或 `ms`；在截圖前等待。
- `actions`：見下表；同一個 browser context/page 會延續，所以上一步登入後下一步可直接拍儀表板，不用重新登入（也可在 shot 裡放 `goto` 重新導覽）。
- `shot.selector`：單發模式用的簡寫，會量測成 `shot.key || "target"` 座標並等待可見。
- `coords`：key → selector 或 `{selector, dx, dy, dw, dh}`（像素微調框選範圍）；量測結果為 `{x,y,w,h,cx,cy}` 百分比。selector 找不到或不可見會直接失敗，避免錄到錯誤游標位置。

### 支援的 action

| `type` | 欄位 | 行為 |
|---|---|---|
| `goto` | `url`, `wait_until`（預設 `load`）, `timeout` | 導覽到網址 |
| `click` | `selector`, `timeout` | 點擊第一個符合元素 |
| `fill` | `selector`, `value` | 直接填入輸入框 |
| `type` | `selector`, `value`, `delay_ms` | 逐字輸入（適合有 autocomplete 的欄位） |
| `press` | `selector`, `key` | 按下鍵盤鍵（預設 `Enter`） |
| `hover` | `selector` | 滑鼠移入 |
| `scroll` | `selector` 或 `y` | 捲動到元素或垂直捲動像素 |
| `wait_for` | `selector`, `state`（預設 `visible`）, `timeout` | 等元素狀態 |
| `wait` | `ms` | 等固定毫秒 |
| `eval` | `script`（可加 `log: true`） | 在頁面執行 JS（例如關閉 cookie 橫幅） |
| `set_viewport` | `width`, `height` | 中途改視窗大小 |

所有 action 都支援 `wait_after_ms`。pageerror 會印到 stderr，dialog 會自動按確定。

### 單發 CLI

```bash
node scripts/capture_ui.mjs \
  --url http://localhost:3000/login \
  --name 01-login-empty \
  --selector "button[type=submit]" --key login_btn \
  --out assets/screens --coords assets/screens/coords.json
```

選項：`--headed` 開可視瀏覽器除錯、`--width/--height` 改視窗、`--wait-for <selector>` 等元素。

### 截圖實務

- 先啟動網站或 dev server 並確認可連線；需要登入時用測試帳號，不要把真實密碼寫進 `capture-plan.json` 或影片。
- 固定視窗尺寸（例如 1440×900）擷取所有畫面，避免同一專案混用大小造成游標位置看起來跳動。
- 想拍「填了字」與「送出的結果」就分兩張 shot；對應 `video-spec.json` 裡 `actions` 切換 `screen`。
- 不要在截圖中暴露客戶個資、真實 token、內部機密；用示範資料或遮罩。
- 若網站有動畫或延遲載入，`wait_for` 後再加 300–800ms `wait`。

## 舞台渲染 `engine/04_render.mjs`

```bash
uv run python engine/run_pipeline.py --spec <spec> --steps render
# 或單獨：
node engine/04_render.mjs --spec <spec> [--out path/raw-video.mp4]
```

- 讀 `video-spec.json`、`work/audio/timeline.json`、`work/broll-manifest.json`、`coords.json` 與 `assets/screens/` 截圖，用 `engine/03_stage_hybrid_c.html` 在 headless Chromium 1920×1080 舞台逐幀渲染 30fps，並透過 ffmpeg 輸出 `work/raw-video.mp4`（H.264 + AAC，含旁白母帶）。
- 渲染前會硬檢查 `timeline.ssot_verified` 與每句 `subtitle == text`，不一致直接報錯，不會偷偷產出不同步的影片。
- 舞台 HTML 完全內嵌 CSS/JS，無外部網路請求；`initStage` 載入 spec、截圖對應（`screenMap`）、旁白頭像與 `screenSlot`；`renderFrame` 每幀更新畫面。
- 固定 1920×1080（16:9）。v1.0 沒有直式舞台；`aspect: "9:16"` 不會改變輸出尺寸。

### 素材對應細節

- 截圖 key：`buildScreenMap` 同時用完整檔名（去副檔名）與數字前綴（`^(\d+)`）當 key。`screen: "01"` → `01-login-empty.png`。
- 筆電螢幕 slot：優先用 `work/broll-manifest.json` 的 `laptop_shot.screen_slot`；沒有時用 spec `gflow.laptop_shot.screen_slot`；最後才用預設 `{left:583, top:296, width:754, height:472}`（內建 `default:laptop` 綠幕圖的座標）。
- 自訂 `screen_slot` 可手動覆蓋自動量測（例如換了自製筆電背景圖）；值為 1920×1080 座標系的像素矩形。
- 若要換旁白頭像，`assets.narrator_image` 指向你的圖片（建議正方形、透明或乾淨底色，圓形遮罩由舞台處理）。
- 內建素材：`assets/defaults/office-opening.jpg`（開場）、`assets/defaults/laptop-desk-green.jpg`（預設筆電綠幕去背圖）、`assets/defaults/narrator-avatar.jpg`（旁白頭像）。

### 想改舞台樣式

`engine/03_stage_hybrid_c.html` 的 CSS 變數 `--accent`、`--gold`、`--paper` 由 spec 的 `brand` 寫入；字體、字級、位置、場景動畫都在該檔。改動後可以先只跑 `--steps render` 快速看結果；若改到 `initStage`/`renderFrame` 的資料契約，請同步更新本篇文件並執行引擎單元測試。不要在此檔引入外部 CDN 或網路字體（會讓渲染卡住或離線失敗）。
