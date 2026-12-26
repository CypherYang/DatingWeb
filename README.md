# 隨機配對聊天室

用 Python socket 寫的一對一配對聊天室。按下「開始配對」，系統會隨機把你和另一位上線的人放進同一個房間，給你們一個題目，聊 10 分鐘。時間到之後，兩個人各自選擇繼續或離開。

用 Docker 一個指令啟動，用瀏覽器就能進入，手機也可以。

## 安裝與啟動

照順序做完 5 個步驟就能使用。指令都是整行複製貼上，不需要手動修改。

### 1. 安裝需要的軟體

| 軟體 | 說明 |
|------|------|
| Docker | macOS、Windows 安裝 [Docker Desktop](https://www.docker.com/products/docker-desktop/)；Linux 安裝 [Docker Engine](https://docs.docker.com/engine/install/) 和 [Compose 外掛](https://docs.docker.com/compose/install/linux/) |
| Git | [下載頁面](https://git-scm.com/downloads)。macOS 第一次執行 `git` 時會自動詢問是否安裝 |

不需要安裝 Python 或 MySQL，它們都在 Docker 裡面。電腦要能上網，並留 2 GB 以上的硬碟空間。

**打開 Docker Desktop，等它顯示 running**，再確認下面兩行都沒有錯誤：

```bash
docker info
docker compose version
```

### 2. 下載程式

```bash
git clone https://github.com/CypherYang/DatingWeb.git
cd DatingWeb
```

後面的指令都要在 `DatingWeb` 資料夾裡執行。

### 3. 產生資料庫密碼

這一步會建立 `.env`，並填入兩組隨機密碼。依你的系統選一個執行，沒有顯示任何訊息就是成功。

macOS、Linux、Windows 的 Git Bash：

```bash
grep -qs '^MYSQL_PASSWORD=.' .env || printf 'MYSQL_ROOT_PASSWORD=%s\nMYSQL_PASSWORD=%s\n' "$(openssl rand -hex 16)" "$(openssl rand -hex 16)" > .env
```

Windows PowerShell：

```powershell
if (-not (Select-String -Path .env -Pattern '^MYSQL_PASSWORD=.' -Quiet -ErrorAction SilentlyContinue)) { "MYSQL_ROOT_PASSWORD=$([guid]::NewGuid().ToString('N'))", "MYSQL_PASSWORD=$([guid]::NewGuid().ToString('N'))" | Set-Content -Encoding ascii .env }
```

重複執行也沒關係，已經有密碼就不會覆蓋。`.env` 不會上傳到 GitHub，每台電腦各自產生一份。

### 4. 啟動

```bash
docker compose up -d --build
```

第一次要下載映像檔並初始化資料庫，通常要幾分鐘，依網路和電腦速度而定。指令會等資料庫準備好才結束，看到 `web` 顯示 `Started` 就完成了，再等約 10 秒讓服務開始回應。

確認四個服務都在執行：

```bash
docker compose ps
```

`mysql`、`auth`、`server`、`web` 的 STATUS 都要是 `Up`，其中 `mysql` 會多顯示 `(healthy)`。

### 5. 開始使用

1. 瀏覽器打開 **http://localhost:8082**
2. 輸入想要的帳號密碼，按「**註冊**」，進入大廳。
3. 開一個**無痕視窗**（或用手機，見「[跨裝置連線](#跨裝置連線)」），註冊**另一個帳號**。
4. 兩邊都按「開始配對」，就會配在一起。

> 配對需要兩個不同的帳號。同一個帳號開兩個分頁不會被配在一起。

### 之後的使用

| 要做什麼 | 在 `DatingWeb` 資料夾執行 |
|------|------|
| 停止（帳號會保留） | `docker compose down` |
| 再次啟動 | `docker compose up -d` |
| 更新到最新版 | `git pull`，再執行 `docker compose up -d --build` |
| 全部重來（帳號會清空） | `docker compose down -v`，再從第 3 步開始 |

啟動失敗時，先看「[常見問題](#常見問題)」。

## 聊天流程

```text
開始配對 ──→ 等待另一個人 ──→ 配對成功，系統給一個題目
                                    │
                              聊 10 分鐘（隨時可以離開）
                                    │
                          時間到：各自選「繼續」或「離開」
                           ┌────────┴────────┐
                       有人離開            兩個人都繼續
                     房間關閉，             各自投票：「抽新題目」
                     回到大廳               或「繼續聊這一題」
                                                │
                                      再聊 10 分鐘（第 2 輪…）
```

規則細節：

| 情況 | 結果 |
|------|------|
| 配對 | 優先配到沒聊過的人；同一個帳號不會配到自己 |
| 時間到，一方選離開 | 房間關閉，另一方會收到通知，可以重新配對 |
| 時間到，沒有在 60 秒內選擇 | 視為離開 |
| 先選「繼續」的人 | 看不到對方選什麼，等兩邊都選完才揭曉，避免互相影響 |
| 兩個人都繼續，題目投票一致 | 照投票結果（新題目 / 繼續聊這題） |
| 兩個人都繼續，題目投票不同 | 系統隨機決定，並告訴雙方這是系統決定的 |
| 抽新題目 | 同一個房間不會抽到已經聊過的題目 |
| 任何一方斷線或關閉網頁 | 視為離開 |

聊天內容只會即時轉給對方，**不會存進資料庫**，server 的 log 也只記訊息長度不記內容。

## 題庫

題目在 `server/topics.py`，分成「價值觀與人生」「選擇與兩難」「科技與未來」「社會與生活」「回憶與自我」「人與人之間」六類，共 57 題。出題原則：

- 開放式，問「你怎麼想、你的經驗」，不要求站在哪一邊，陌生人也能很快聊起來
- 不預設性別角色
- 避開容易吵起來的政治與宗教議題

要新增或刪除題目，直接改 `topics.py`，再重新啟動 server（`docker compose up -d --build`）。server 啟動時會把資料庫的 `chat_topics` 資料表同步成 `topics.py` 的內容。

## 調整時間

在 `docker-compose.yml` 的 `server` 服務裡：

| 設定 | 預設 | 說明 |
|------|------|------|
| `CHAT_SECONDS` | 600 | 每一輪聊幾秒。測試流程時改成 `30` 會方便很多 |
| `DECIDE_SECONDS` | 60 | 時間到之後，選擇「繼續/離開」的秒數 |

改完執行 `docker compose up -d --build`。要測「時間到」之後的流程，把兩個值調短，然後兩邊都不要主動離開，等倒數歸零。

## 跨裝置連線

| 在哪裡開 | 網址 |
|------|------|
| 跑 Docker 的這台電腦 | http://localhost:8082 |
| 同一個網路的其他電腦或手機 | `http://<這台電腦的 IP>:8082` |

查這台電腦的 IP：

```bash
ipconfig getifaddr en0        # macOS（沒有顯示的話，把 en0 換成 en1）
ipconfig                      # Windows，看「IPv4 位址」
hostname -I                   # Linux，看第一個位址
```

會得到類似 `192.168.1.10` 的數字，其他裝置就打開 http://192.168.1.10:8082 。

## 停止與清除

```bash
docker compose down              # 停止，資料保留
docker compose down -v           # 停止並清空資料庫（帳號都會不見）
docker compose down -v --rmi all # 再加上刪除這個專案建置的映像檔
```

### 清空整台電腦的 Docker

> **警告**：下面三行會刪除**整台電腦上所有**的 Docker 容器、資料和映像檔，包括其他專案的資料庫。只清這個專案的話，用上面的 `docker compose down -v --rmi all` 就夠了。

```bash
docker rm -f $(docker ps -aq)                # 刪除所有容器
docker volume rm -f $(docker volume ls -q)   # 刪除所有資料
docker rmi -f $(docker images -aq)           # 刪除所有映像檔
```

## 常見問題

| 狀況 | 處理方式 |
|------|------|
| `required variable MYSQL_PASSWORD is missing a value: 請先建立 .env` | `.env` 不存在，或裡面的密碼是空的。執行「安裝與啟動」第 3 步 |
| `destination path 'DatingWeb' already exists` | 這台電腦已經下載過。不用重新 clone，執行 `cd DatingWeb` 再 `git pull` |
| `dependency failed to start: container ... is unhealthy`，或 log 出現 `Access denied for user 'chatuser'` | `.env` 的密碼和資料庫第一次建立時不同，常見於刪掉資料夾又重新下載。執行 `docker compose down -v`（帳號會清空），再重新啟動 |
| `Conflict. The container name "/mysql" is already in use` | 舊版的容器還在。先 `git pull` 更新到最新版；還是出現的話，到舊的資料夾執行 `docker compose down` |
| 資料庫出現 `Unknown column 'password_hash'` | 資料庫是舊版 schema 留下來的。執行 `docker compose down -v` 清掉再重建（帳號要重新註冊） |
| 網頁顯示「無法連上這個網站」 | 執行 `docker compose ps` 確認 `web` 有在跑；沒有的話執行 `docker compose up -d --build`。網址是 `http://`，不是 `https://`，埠是 8082 |
| 其他裝置打不開網頁 | 不能用 `localhost`，要用 `http://<IP>:8082`；確認在同一個網路、防火牆沒擋 8082。學校 Wi-Fi 常會擋裝置互連，改用手機熱點 |
| 一直停在「正在尋找聊天對象」 | 需要另一個**不同帳號**的人也按「開始配對」。自己測試的話，用另一個瀏覽器視窗註冊第二個帳號 |
| 網頁顯示「與伺服器的連線中斷了」 | 伺服器重新啟動或關掉了，重新整理頁面再登入一次 |
| `docker compose` 找不到指令或連不到 Docker | Docker Desktop 沒有打開，打開後等它顯示 running |
| 登入時顯示「帳號或密碼錯誤」 | 帳號還沒註冊，或密碼打錯。第一次使用要按「註冊」 |
| 改了程式但沒有效果 | 要加 `--build` 重新建置：`docker compose up -d --build` |
| `port is already allocated` 或 `address already in use` | 這台電腦的 8082 埠被占用。在 `.env` 最後加一行 `HOST_PORT=8090`，再執行 `docker compose up -d`，網址改成 http://localhost:8090 |

## 專案結構

```text
DatingWeb/
├── auth/                  驗證服務（只在容器網路內）
│   ├── auth.py            註冊、登入、密碼雜湊
│   └── requirements.txt   pymysql、bcrypt
├── server/                聊天服務（只在容器網路內）
│   ├── server.py          配對、房間、計時、訊息轉送
│   └── topics.py          題庫，啟動時同步到資料庫
├── web/                   網頁版（port 8082）
│   ├── gateway.py         轉接服務：提供網頁，並把 WebSocket 轉成 TCP
│   └── static/index.html  網頁介面
└── docker-compose.yml     MySQL、auth、server、web 四個服務
```

## 技術架構

```text
瀏覽器（電腦或手機）
   │  WebSocket
   ▼
web :8082  轉接服務 ──┐
                      │  TCP socket，一行一則 JSON
                      ├──→ auth   :8080   註冊、登入
                      └──→ server :8080   配對、房間、計時、訊息轉送
                                │
                                └──→ MySQL :3306   帳號、題庫
```

### 資料庫

| 資料表 | 內容 |
|------|------|
| `users` | `id`、`username`、`password_hash`（bcrypt 雜湊值，不是明文） |
| `chat_topics` | 題庫，server 啟動時與 `topics.py` 同步 |

聊天訊息沒有對應的資料表，內容不落地。

### 通訊協定

每則訊息是一行 JSON。TCP 是串流，所以用換行符號切出每一則。

| 方向 | 內容 |
|------|------|
| client → server | `find`（開始配對）、`message`、`decision`（`continue` / `leave`）、`topic_vote`（`new` / `keep`）、`leave` |
| server → client | `waiting`、`matched`、`message`、`time_up`、`decision_wait`、`topic_choice`、`topic_wait`、`new_round`、`partner_left`、`left`、`error` |

### 設計重點

- **房間狀態機**：每個房間有三種狀態：`chatting`（聊天中）→ `deciding`（時間到，等兩人選繼續或離開）→ `topic_choice`（兩人都繼續，等題目投票）→ 回到 `chatting`。狀態轉換都由 server 決定，client 只負責顯示和送出選擇。
- **計時由 server 負責**：server 有一條背景執行緒，每 0.5 秒檢查哪個房間的時間到了。瀏覽器只是照 server 告知的「剩幾秒」倒數顯示，不會影響結果。
- **threading**：auth 和 server 每個連線開一條執行緒；配對佇列、房間、玩家名單都由同一把鎖保護，避免兩個人同時按配對時被重複配對。
- **網頁版轉接服務**：瀏覽器不能直接開 TCP socket，所以 `web/gateway.py` 把 WebSocket 訊息轉成 server 的協定。使用者名稱由轉接服務在登入成功後自己填入，不採用瀏覽器送來的值，所以無法冒充別人。WebSocket 的握手與資料框是照 RFC 6455 自己實作的，只用 Python 標準函式庫。

| 技術 | 用途 |
|------|------|
| Python 3.11 | auth、server、web 的開發語言 |
| socket（TCP） | gateway 與 auth、server 之間的連線 |
| threading | 同時服務多個連線、房間計時 |
| asyncio + WebSocket | 網頁版的轉接服務 |
| HTML / CSS / JavaScript | 網頁介面，沒有使用框架 |
| bcrypt | 密碼雜湊 |
| MySQL 8.0 | 儲存帳號與題庫 |
| Docker Compose | 一個指令啟動四個服務 |

## 安全性

- **密碼以 bcrypt 雜湊儲存**，每個帳號有獨立的 salt，所以兩個人用同樣的密碼，資料庫裡的值也不一樣，沒辦法用單一彩虹表一次破解多個帳號，也無法從雜湊值反推回原始密碼。登入時用 `bcrypt.checkpw()` 比對，不做字串相等比較。
- **聊天內容不寫進資料庫**，server 的 log 只記訊息長度。
- **使用者名稱由 gateway 在登入成功後自己填入**，不信任瀏覽器送來的值，所以無法冒充其他使用者。

## 查看帳號密碼
cd ~/Desktop/DatingWeb && docker compose exec mysql sh -c 'mysql -uchatuser -p"$MYSQL_PASSWORD" --default-character-set=utf8mb4 chatdb -t -e "SELECT id, username, password_hash FROM users;"'


