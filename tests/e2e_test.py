"""隨機配對聊天室的端對端測試（只新增、不修改既有程式）。

每個測試都像真的瀏覽器一樣，用 WebSocket 連到 web，走完
瀏覽器 → web →（ai）→ auth / server → MySQL 的完整路徑。

執行方式（Windows）：雙擊 tests/run_tests.bat
結果會印在畫面上，並存到 tests/test_results.json。
"""
import asyncio, datetime, json, os, platform, random, socket, string, time
import pymysql, websockets

WS = os.getenv("WS_URL", "ws://localhost:8082/ws")
AUTH = (os.getenv("AUTH_HOST", "localhost"), int(os.getenv("AUTH_PORT", "8080")))
CHAT_S = float(os.getenv("CHAT_SECONDS", "3"))
DEC_S = float(os.getenv("DECIDE_SECONDS", "3"))
DB = dict(host=os.getenv("DB_HOST", "127.0.0.1"), port=int(os.getenv("DB_PORT", "3306")),
          user="chatuser", password=os.getenv("DB_PASSWORD", "chatpassword"), database="chatdb")
RUN = "".join(random.choices(string.ascii_lowercase, k=5))
_n = 0
results = []


def name(tag="u"):
    global _n
    _n += 1
    return f"{tag}{RUN}{_n}"


class User:
    def __init__(self, username=None):
        self.name = username or name()

    async def open(self):
        self.ws = await websockets.connect(WS, max_size=None)
        return self

    async def send(self, **kw):
        await self.ws.send(json.dumps(kw))

    async def recv(self, timeout=2.0):
        while True:
            d = json.loads(await asyncio.wait_for(self.ws.recv(), timeout))
            if not str(d.get("message", "")).startswith("不知道怎麼說"):  # 略過 AI 的使用說明
                return d

    async def expect(self, event, timeout=2.0):
        d = await self.recv(timeout)
        got = d.get("event") or d.get("type")
        assert got == event, f"預期 {event}，收到 {d}"
        return d

    async def silent(self, seconds=0.5):
        try:
            d = await self.recv(seconds)
        except asyncio.TimeoutError:
            return
        raise AssertionError(f"不該收到訊息，卻收到 {d}")

    async def auth(self, action="signup", pw="pw123456"):
        await self.send(type=action, username=self.name, password=pw)
        return await self.expect("auth_result", 5)

    async def close(self):
        await self.ws.close()


async def login_user(username=None, action="signup"):
    u = await User(username).open()
    r = await u.auth(action)
    assert r["ok"], r
    return u


async def pair(a=None, b=None):
    a, b = a or await login_user(), b or await login_user()
    await a.send(type="find"); await a.expect("waiting")
    await b.send(type="find")
    return a, b, await a.expect("matched"), await b.expect("matched")


async def to_deciding(a, b):
    await a.expect("time_up", CHAT_S + 2); await b.expect("time_up", 2)


async def done(*users):
    for u in users:
        await u.close()
    await asyncio.sleep(0.2)


def query(sql, args=()):
    c = pymysql.connect(**DB)
    try:
        with c.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall()
    finally:
        c.close()


def tcp_ask(addr, *objs, read=1):
    s = socket.create_connection(addr, 3); s.settimeout(3)
    f = s.makefile("rw", encoding="utf-8")
    out = []
    for o in objs:
        f.write(json.dumps(o) + "\n"); f.flush()
        out.append(f.readline().strip())
    return s, out


# ---------- 帳號 ----------
async def t01():
    "註冊新帳號後直接登入"
    u = await login_user(); await done(u); return "auth_result ok = true"

async def t02():
    "重複註冊同一個帳號"
    u = await login_user(); v = await User(u.name).open(); r = await v.auth()
    assert not r["ok"]; await done(u, v); return r["message"]

async def t03():
    "密碼錯誤／帳號不存在"
    u = await login_user(); v = await User(u.name).open()
    r1 = await v.auth("login", "wrong"); w = await User().open(); r2 = await w.auth("login")
    assert not r1["ok"] and not r2["ok"] and r1["message"] == r2["message"]
    await done(u, v, w); return f"兩者都回「{r1['message']}」"

async def t04():
    "不合規定的帳號（空白、冒號、21 字、空的）"
    u = await User().open()
    for bad in ("a b", "a:b", "x" * 21, ""):
        await u.send(type="signup", username=bad, password="x")
        assert not (await u.expect("auth_result"))["ok"], bad
    await done(u); return "4 種都被拒絕"

async def t05():
    "密碼以 bcrypt 儲存，相同密碼雜湊值不同"
    a, b = await login_user(), await login_user()
    h = [query("SELECT password_hash FROM users WHERE username=%s", (x.name,))[0][0] for x in (a, b)]
    assert all(x.startswith("$2b$") for x in h) and h[0] != h[1]; await done(a, b)
    return f"{h[0][:7]}…，兩筆不同"

async def t06():
    "未登入就要求配對"
    u = await User().open(); await u.send(type="find"); r = await u.expect("error")
    await done(u); return r["message"]

# ---------- 配對 ----------
async def t07():
    "一個人等待，第二個人加入後配對成功"
    a, b, ma, mb = await pair()
    assert ma["partner"] == b.name and mb["partner"] == a.name and ma["topic"] == mb["topic"]
    await done(a, b); return "雙方看到對方名稱與同一個題目"

async def t08():
    "同一帳號開兩個分頁，不會配到自己"
    a = await login_user(); a2 = await login_user(a.name, "login")
    await a.send(type="find"); await a.expect("waiting")
    await a2.send(type="find"); await a2.expect("waiting"); await a.silent()
    await done(a, a2); return "兩個分頁都停在等待"

async def t09():
    "等待中取消"
    a = await login_user(); await a.send(type="find"); await a.expect("waiting")
    await a.send(type="leave"); r = await a.expect("left"); assert r["reason"] == "cancel"
    b = await login_user(); await b.send(type="find"); await b.expect("waiting")
    await done(a, b); return "回到大廳，之後不會被配到"

async def t10():
    "40 人同時按下配對"
    us = [await login_user() for _ in range(40)]  # 逐一登入，只讓「配對」同時發生
    await asyncio.gather(*[u.send(type="find") for u in us])
    async def matched(u):
        d = await u.recv(5)
        return d if d.get("event") == "matched" else await u.expect("matched", 5)
    ms = await asyncio.gather(*[matched(u) for u in us])
    p = {u.name: m["partner"] for u, m in zip(us, ms)}
    assert all(p[p[k]] == k and p[k] != k for k in p); await done(*us)
    return "剛好 20 個房間，沒有人被重複配對"

# ---------- 聊天 ----------
async def t11():
    "訊息只送給同房間的對方"
    a, b, *_ = await pair(); c, d, *_ = await pair()
    await a.send(type="message", text="哈囉 <b>hi</b>"); m = await b.expect("message")
    assert m["text"] == "哈囉 <b>hi</b>" and m["from"] == a.name
    await asyncio.gather(c.silent(), d.silent()); await done(a, b, c, d); return "對方收到，另一個房間沒收到"

async def t12():
    "501 字的訊息"
    a, b, *_ = await pair(); await a.send(type="message", text="字" * 501); r = await a.expect("error")
    await b.silent(); await done(a, b); return r["message"]

async def t13():
    "瀏覽器偽造 username 欄位"
    a, b, *_ = await pair(); await a.send(type="message", text="hi", username="admin")
    m = await b.expect("message"); assert m["from"] == a.name; await done(a, b); return "對方仍看到真正的帳號"

async def t14():
    "聊天內容不寫入資料庫"
    t = sorted(r[0] for r in query("SHOW TABLES")); assert t == ["chat_topics", "users"]; return "只有 " + "、".join(t) + " 兩張表"

# ---------- 時間到之後 ----------
async def t15():
    "時間到，雙方收到通知"
    a, b, *_ = await pair(); t = time.time(); await to_deciding(a, b); dt = time.time() - t
    assert CHAT_S - .2 <= dt <= CHAT_S + 1; await done(a, b); return f"設定 {CHAT_S:.0f} 秒，實際 {dt:.1f} 秒"

async def t16():
    "先選繼續的人看不到對方的選擇"
    a, b, *_ = await pair(); await to_deciding(a, b)
    await a.send(type="decision", choice="continue"); r = await a.expect("decision_wait"); await b.silent()
    assert set(r) == {"event", "decide_seconds"}; await done(a, b); return "只收到「等待對方」，對方沒有收到通知"

async def vote(v1, v2):
    a, b, ma, _ = await pair(); await to_deciding(a, b)
    await a.send(type="decision", choice="continue"); await a.expect("decision_wait")
    await b.send(type="decision", choice="continue"); await a.expect("topic_choice"); await b.expect("topic_choice")
    await a.send(type="topic_vote", choice=v1); await a.expect("topic_wait"); await b.send(type="topic_vote", choice=v2)
    ra, rb = await a.expect("new_round"), await b.expect("new_round"); await done(a, b)
    assert ra == rb and ra["round"] == 2; return ma["topic"], ra

async def t17():
    "都繼續，都投「新題目」"
    old, r = await vote("new", "new"); assert r["topic"] != old and r["reason"] == "agree"; return "第 2 輪，題目不同"

async def t18():
    "都繼續，都投「繼續這題」"
    old, r = await vote("keep", "keep"); assert r["topic"] == old and r["kept"]; return "第 2 輪，題目相同"

async def t19():
    "都繼續，題目投票不同"
    _, r = await vote("new", "keep"); assert r["reason"] == "random"; return "系統隨機決定並告知雙方"

async def t20():
    "一方選離開"
    a, b, *_ = await pair(); await to_deciding(a, b); await a.send(type="decision", choice="leave")
    await a.expect("left"); r = await b.expect("partner_left"); assert r["reason"] == "left"; await done(a, b); return "房間關閉，對方收到通知"

async def t21():
    "一方選繼續，另一方沒回應"
    a, b, *_ = await pair(); await to_deciding(a, b); await a.send(type="decision", choice="continue"); await a.expect("decision_wait")
    r = await a.expect("partner_left", DEC_S + 2); s = await b.expect("left"); assert r["reason"] == s["reason"] == "timeout"
    await done(a, b); return "沒回應的人視為離開"

async def t22():
    "聊天中直接關閉網頁"
    a, b, *_ = await pair(); t = time.time(); await a.close(); r = await b.expect("partner_left"); assert r["reason"] == "disconnected"
    dt = time.time() - t; await done(b); return "對方立刻收到離線通知"

async def t23():
    "同一帳號同時註冊 20 次"
    n = name("race")
    def one():
        s, o = tcp_ask(AUTH, {"type": "register", "username": n, "password": "x"}); s.close(); return o[0]
    out = await asyncio.gather(*[asyncio.to_thread(one) for _ in range(20)])
    c = query("SELECT COUNT(*) FROM users WHERE username=%s", (n,))[0][0]
    assert c == 1 and sum("註冊成功" in o for o in out) == 1, f"{c} 筆"; return "只有 1 次成功，資料庫只有 1 筆"

# ---------- 已知限制（INFO：不算通過或失敗，只記錄目前的行為） ----------
async def l1():
    "連續輸入錯誤密碼 30 次"
    u = await login_user(); v = await User(u.name).open()
    for _ in range(30): assert not (await v.auth("login", "bad"))["ok"]
    r = await v.auth("login"); await done(u, v); return "沒有被鎖定，第 31 次用正確密碼仍可登入" if r["ok"] else "被鎖定"


async def l2():
    "剛聊過的兩個人離開後再配對"
    a, b, *_ = await pair(); again = 0
    for _ in range(10):
        await a.send(type="leave"); await a.expect("left"); await b.expect("partner_left")
        await a.send(type="find"); await a.expect("waiting"); await b.send(type="find")
        again += (await a.expect("matched"))["partner"] == b.name; await b.expect("matched")
    await done(a, b); return f"{again}/10 次又配到同一個人"

async def l3():
    "40 人同時註冊"
    async def one():
        u = await User().open(); t = time.time()
        await u.send(type="signup", username=u.name, password="x"); r = await u.expect("auth_result", 60)
        await u.close(); return r["ok"], r["message"] if not r["ok"] else "", time.time() - t
    rs = await asyncio.gather(*[one() for _ in range(40)])
    bad = {m for ok, m, _ in rs if not ok}
    return f"{sum(r[0] for r in rs)}/40 成功，最久 {max(r[2] for r in rs):.1f} 秒，失敗訊息 {bad or '無'}"


async def wait_ready():
    for _ in range(60):
        try:
            u = await User().open(); r = await u.auth(); await u.close()
            if r["ok"]: return
        except (OSError, AssertionError, asyncio.TimeoutError, websockets.exceptions.WebSocketException):
            pass
        await asyncio.sleep(1)
    raise SystemExit("等了 60 秒，服務還沒有準備好")


async def main():
    await wait_ready()
    mysql = query("SELECT VERSION()")[0][0]
    env = f"{datetime.datetime.now():%Y-%m-%d %H:%M}，Python {platform.python_version()}，MySQL {mysql}，{os.cpu_count()} 核心"
    print("測試環境：" + env)
    T = [v for k, v in sorted(globals().items()) if k[0] in "tl" and k[1:].isdigit()]
    T.sort(key=lambda f: (f.__name__[0] == "l", f.__name__))
    for f in T:
        try:
            ok, msg = True, await f()
        except Exception as e:
            ok, msg = False, f"{type(e).__name__}: {e}"
        tag = ("PASS" if ok else "FAIL") if f.__name__[0] == "t" else "INFO"
        results.append(dict(id=f.__name__.upper(), title=f.__doc__, status=tag, actual=msg))
        print(f"{tag} {f.__name__.upper()} {f.__doc__} → {msg}")
    p = sum(r["status"] == "PASS" for r in results); t = sum(r["status"] != "INFO" for r in results)
    print(f"\n{p}/{t} 通過")
    json.dump({"environment": env, "results": results}, open("test_results.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

asyncio.run(main())
