# AI 協助回覆與自動測試

只新增檔案，沒有修改 auth、server、web 的任何程式。需要 Docker Compose 2.24 以上（用 `docker compose version` 查看）。

## 功能

每輪只有 10 分鐘，時間寶貴。有想法但不知道怎麼組織成句子時：

1. 在輸入框打 `/`（或按左邊的 `/` 按鈕），會跳出兩個選項，先點哪個都可以：
   - **關鍵字**：說什麼，例如 `週末 爬山 累 但開心`
   - **語氣**：怎麼說，例如 `輕鬆一點，反問他`。想要顏文字也寫在這裡，例如 `可愛一點，加顏文字`
   點另一項時，輸入框會換成那一項，已經打好的內容縮到上方一行，點一下就能回去修改。兩項都填或只填一項都可以
2. 按 Enter，灰色小字 `/ 週末 爬山 累 但開心 (輕鬆一點，反問他)` 會留在自己的聊天紀錄裡，下面的綠色虛線框是草稿，兩者都只有自己看得到
3. 按「修改」可以直接改整句。按「送出」或輸入 `@ok`，才會傳給對方

話說到一半時，在句尾打 `/`（例如 `今天去爬山/`），AI 會接著往下寫，前面的字不會變。
選單開著時，用上下鍵選擇、按 Enter 確認。開始填之後，Enter 是產生草稿，Tab 可以換到另一項，Esc 是取消。

- 想傳送以 `/` 開頭的普通訊息時，先按 Esc 關閉選單再按 Enter；或連按兩次「送出」鍵（第一次會先提醒）
- AI 只能整理你打的內容，不可以替你編造時間、地點、感受或看法。只填語氣、資料不夠時，草稿會留空格，例如 `上次去[地點][做什麼]，超開心！你呢？`，點空格填好才能送出。它仍可能出錯，送出前請看一遍草稿
- 每個帳號 10 分鐘最多用 10 次，可以在 `ai/.env` 加上 `AI_LIMIT=20` 之類的設定調整
- 使用 `/` 時，自己輸入的文字、目前的題目和**最近 3 則對話（包含對方的訊息）**會送到 Google Gemini，讓句子接得上。大廳有一行說明，但沒有寫出 Google，找同學試用前請先告知（見試用問卷）。對話只放在記憶體，換題目或離開就清空。則數可以在 `ai/.env` 用 `AI_HISTORY` 調整，0 代表不傳
- 主要模型忙線，或 3 秒內沒有回答時，會自動同時問備用模型，誰先回答就用誰。`docker compose logs ai` 會列出每次用了哪個模型、花了幾秒

| 檔案 | 用途 |
|---|---|
| `ai/ai_proxy.py` | 站在 web 和 server 中間，處理草稿並呼叫 Gemini |
| `ai/web/slash_menu.html` | `/` 選單的畫面和操作 |
| `ai/web/ai_draft.html` | 草稿的樣式（綠色虛線框），修改後執行 `docker compose restart web` |
| `ai/web/theme.html` | 明亮的配色，以及大廳右上角的 ☽ 夜間按鈕（切換回原本的深色） |
| `ai/web/start_web.py` | web 啟動時把上面三個檔案加進網頁，不改原本的 `index.html` |

## 安裝

1. 把 `ai/`、`tests/`、`docker-compose.override.yml` 放到專案最外層（和 `docker-compose.yml` 同一層）。
2. 確認專案最外層已經有 `.env`（從 `.env.example` 複製，填入兩個資料庫密碼）。
3. 到 https://aistudio.google.com/apikey 申請金鑰。
4. 把 `ai/.env.example` 複製成 `ai/.env`，在 `GEMINI_API_KEY=` 後面貼上金鑰。這個檔案已被 .gitignore 排除。
5. 執行 `docker compose up -d --build`，再執行 `docker compose logs ai`，要看到 `GEMINI_API_KEY is set`。
6. 開兩個瀏覽器配對後，照上面的步驟試一次。

如果顯示「暫時無法整理」，看 `docker compose logs ai` 的訊息：

| 訊息 | 意思 |
|---|---|
| `GEMINI_API_KEY is not set` | `ai/.env` 沒有建立或沒有填金鑰 |
| `HTTP 400`、`401` 或 `403` | 金鑰不正確，或沒有權限 |
| `HTTP 404` | 模型名稱不對，改 `ai/.env` 的 `GEMINI_MODEL` |
| `HTTP 503` | 模型太忙，程式會自動換成備用模型 |
| `HTTP 429` | 免費額度用完或問太快，等一下再試 |
| `TimeoutError` | Gemini 太久沒回應，再試一次；常發生時，把 `ai/.env` 的兩個模型對調 |
| `URLError` | 這台電腦連不到網路 |

不想使用時，把 `docker-compose.override.yml` 改名，再執行 `docker compose up -d --build --remove-orphans`。

## 執行自動測試

Windows 直接雙擊 `tests/run_tests.bat`。Mac 在專案最外層執行：

```bash
docker compose down
F="-p dwtest -f docker-compose.yml -f docker-compose.override.yml -f tests/docker-compose.test.yml"
docker compose $(echo $F) up -d --build web
docker compose $(echo $F) run --rm tests
docker compose $(echo $F) down -v
```

測試使用獨立的資料庫，不會動到平常的帳號。結果會存到 `tests/test_results.json`。測試完用 `docker compose up -d` 啟動平常的版本。

## 檢查真實的 Gemini 有沒有編造

上面的測試用的是模擬的 Gemini，檢查不到這一點。用 `docker compose up -d --build` 啟動後，雙擊 `tests/try_gemini.bat`，約一分鐘會印出 10 組輸入和草稿，由人逐句檢查（會用掉 10 次免費額度）。Mac 執行：

```bash
docker compose cp tests/try_gemini.py ai:/tmp/try_gemini.py
docker compose exec ai python /tmp/try_gemini.py
```
