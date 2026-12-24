# 配對聊天伺服器
#
# 流程：
#   1. 使用者送 find，進入等待佇列；有兩個人在等就配成一對，放進同一個房間
#   2. 房間開始時，系統隨機給一個題目，兩個人聊 CHAT_SECONDS 秒（預設 10 分鐘）
#   3. 時間到，兩個人各自選「繼續」或「離開」
#        任何一方離開 → 房間關閉
#        兩個都繼續   → 各自投票「抽新題目」或「繼續聊這題」，再聊一輪
#   4. 任何時候都可以按離開；斷線視同離開
#
# 通訊協定：TCP，一行一則 JSON。
#   client → server：{"type": "find" | "message" | "decision" | "topic_vote" | "leave", ...}
#   server → client：{"event": "waiting" | "matched" | "message" | "time_up" | ...}

import json
import os
import queue
import random
import socket
import threading
import time
import traceback

import pymysql
from dotenv import load_dotenv

from topics import DEFAULT_TOPICS

load_dotenv()

PORT = 8080
CHAT_SECONDS = int(os.getenv("CHAT_SECONDS", "600"))  # 每一輪聊多久
DECIDE_SECONDS = int(os.getenv("DECIDE_SECONDS", "60"))  # 選「繼續/離開」的時間，沒回應視為離開
MAX_MESSAGE_CHARS = 500
MAX_USERNAME_CHARS = 20
MAX_PENDING_LINES = 100  # 每條連線最多積壓幾則待送訊息

GREEN = "\033[32m"
RED = "\033[31m"
RESET = "\033[0m"
YELLOW = "\033[33m"

# 房間狀態
CHATTING = "chatting"  # 聊天中
DECIDING = "deciding"  # 時間到，等兩個人選繼續或離開
TOPIC_CHOICE = "topic_choice"  # 兩個人都繼續，等投票決定題目

FALLBACK_TOPIC = (0, "自由聊", "今天想聊什麼就聊什麼，從最近發生的一件事開始吧。")

# 所有會被改動的共享狀態都由 lock 保護
lock = threading.RLock()
players = {}  # socket -> Player
waiting = []  # 正在等配對的 Player，先來的在前面
rooms = {}  # room id -> Room
met = {}  # username -> 遇過的 username 集合，配對時優先找沒聊過的人
next_room_id = 1
TOPICS = []  # [(id, 分類, 題目)]，啟動時從資料庫讀進來


class Player:
    def __init__(self, sock, username):
        self.sock = sock
        self.username = username
        self.room = None


class Room:
    def __init__(self, room_id, a, b):
        self.id = room_id
        self.players = (a, b)
        self.topic = None
        self.used_topic_ids = set()  # 這個房間已經出過的題目，換新題目時不重複
        self.round = 0
        self.state = CHATTING
        self.deadline = 0.0
        self.decisions = {}  # Player -> "continue" | "leave"
        self.votes = {}  # Player -> "new" | "keep"


# ---------- 資料庫：只負責題庫 ----------


def get_db_connection():
    return pymysql.connect(
        host=os.getenv("DATABASE_HOST"),
        user=os.getenv("DATABASE_USER"),
        password=os.getenv("DATABASE_PASSWORD"),
        database=os.getenv("DATABASE_NAME"),
        autocommit=True,
        connect_timeout=5,
        read_timeout=5,
        write_timeout=5,
    )


def sync_topics(conn):
    """讓資料庫的 chat_topics 和 topics.py 一致，再把題目讀進記憶體。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_topics (
                id INT PRIMARY KEY AUTO_INCREMENT,
                category VARCHAR(32) NOT NULL,
                content VARCHAR(255) NOT NULL UNIQUE
            );
            """
        )
        wanted = {content: category for category, content in DEFAULT_TOPICS}

        cur.execute("SELECT id, category, content FROM chat_topics;")
        existing = {content: (topic_id, category) for topic_id, category, content in cur.fetchall()}

        removed = [(tid,) for content, (tid, _) in existing.items() if content not in wanted]
        if removed:
            cur.executemany("DELETE FROM chat_topics WHERE id = %s;", removed)
        added = [(cat, content) for content, cat in wanted.items() if content not in existing]
        if added:
            cur.executemany("INSERT INTO chat_topics (category, content) VALUES (%s, %s);", added)
        recategorized = [
            (cat, content)
            for content, cat in wanted.items()
            if content in existing and existing[content][1] != cat
        ]
        if recategorized:
            cur.executemany("UPDATE chat_topics SET category = %s WHERE content = %s;", recategorized)

        cur.execute("SELECT id, category, content FROM chat_topics;")
        loaded = list(cur.fetchall())
    print(
        f"{GREEN}Topics synced: {len(loaded)} total, "
        f"{len(added)} added, {len(removed)} removed.{RESET}"
    )
    return loaded


# ---------- 傳送 ----------


outboxes = {}  # socket -> 待送訊息的 Queue


def send_line(sock, text):
    """只把訊息放進佇列，不會阻塞，所以持有 lock 時呼叫也安全。"""
    outbox = outboxes.get(sock)
    if outbox is None:
        return
    try:
        outbox.put_nowait((text + "\n").encode("utf-8"))
    except queue.Full:  # 對方一直不收，直接斷線
        shutdown(sock)


def shutdown(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def writer(sock, outbox):
    """每條連線一條傳送執行緒，慢的連線只會卡住自己。"""
    while True:
        data = outbox.get()
        if data is None:
            break
        try:
            sock.sendall(data)
        except OSError:
            shutdown(sock)
            break


def send_event(player, event, **fields):
    send_line(player.sock, json.dumps({"event": event, **fields}, ensure_ascii=False))


def topic_payload(topic):
    return {"category": topic[1], "content": topic[2]}


def other_player(room, player):
    return room.players[1] if room.players[0] is player else room.players[0]


# ---------- 房間流程（呼叫前都要已經持有 lock） ----------


def pick_topic(room):
    pool = [t for t in TOPICS if t[0] not in room.used_topic_ids]
    if not pool:  # 這個房間已經把題庫聊完一輪了，重新開始
        room.used_topic_ids.clear()
        pool = list(TOPICS)
    topic = random.choice(pool) if pool else FALLBACK_TOPIC
    room.used_topic_ids.add(topic[0])
    return topic


def begin_round(room, topic, kept=False, reason=None):
    room.round += 1
    room.topic = topic
    room.state = CHATTING
    room.deadline = time.time() + CHAT_SECONDS
    room.decisions.clear()
    room.votes.clear()
    for p in room.players:
        if room.round == 1:
            send_event(
                p,
                "matched",
                partner=other_player(room, p).username,
                topic=topic_payload(topic),
                round=1,
                remaining=CHAT_SECONDS,
            )
        else:
            send_event(
                p,
                "new_round",
                topic=topic_payload(topic),
                round=room.round,
                remaining=CHAT_SECONDS,
                kept=kept,
                reason=reason,
            )


def start_room(a, b):
    global next_room_id
    room = Room(next_room_id, a, b)
    next_room_id += 1
    rooms[room.id] = room
    a.room = b.room = room
    met.setdefault(a.username, set()).add(b.username)
    met.setdefault(b.username, set()).add(a.username)
    print(f"{YELLOW}[room {room.id}] {a.username} + {b.username}{RESET}")
    begin_round(room, pick_topic(room))


def close_room(room):
    for p in room.players:
        p.room = None
    rooms.pop(room.id, None)
    print(f"{YELLOW}[room {room.id}] closed after {room.round} round(s){RESET}")


def enter_deciding(room):
    room.state = DECIDING
    room.deadline = time.time() + DECIDE_SECONDS
    for p in room.players:
        send_event(p, "time_up", decide_seconds=DECIDE_SECONDS)


def expire_decisions(room):
    """選擇時間到：沒回應的人視為離開。"""
    a, b = room.players
    decisions = dict(room.decisions)
    close_room(room)
    for p, partner in ((a, b), (b, a)):
        if decisions.get(p) == "continue":
            send_event(p, "partner_left", reason="timeout")
        else:
            send_event(p, "left", reason="timeout")


def resolve_votes(room):
    votes = list(room.votes.values())
    if len(votes) == 2 and votes[0] != votes[1]:
        choice, reason = random.choice(["new", "keep"]), "random"  # 意見不同，交給系統決定
    elif len(votes) == 2:
        choice, reason = votes[0], "agree"
    elif len(votes) == 1:  # 另一個人沒回應，照有回應的人
        choice, reason = votes[0], "single"
    else:
        choice, reason = random.choice(["new", "keep"]), "random"

    if choice == "new":
        begin_round(room, pick_topic(room), kept=False, reason=reason)
    else:
        begin_round(room, room.topic, kept=True, reason=reason)


# ---------- 使用者動作 ----------


def enqueue(player):
    with lock:
        if player.room is not None:
            send_event(player, "error", message="你已經在房間裡了")
            return
        if player in waiting:
            send_event(player, "waiting")
            return

        # 同一個帳號開兩個分頁時，不要配到自己
        candidates = [p for p in waiting if p.username != player.username]
        if not candidates:
            waiting.append(player)
            send_event(player, "waiting")
            return

        # 在等的人當中，優先配沒聊過的；都聊過了就隨機選一個
        seen = met.get(player.username, set())
        fresh = [p for p in candidates if p.username not in seen]
        partner = random.choice(fresh or candidates)
        waiting.remove(partner)
        start_room(partner, player)


def leave(player):
    """使用者按離開：取消等待，或結束目前的房間。"""
    with lock:
        if player in waiting:
            waiting.remove(player)
            send_event(player, "left", reason="cancel")
        elif player.room is not None:
            room = player.room
            partner = other_player(room, player)
            close_room(room)
            send_event(partner, "partner_left", reason="left")
            send_event(player, "left", reason="self")


def disconnect(player):
    with lock:
        if player in waiting:
            waiting.remove(player)
        if player.room is not None:
            room = player.room
            partner = other_player(room, player)
            close_room(room)
            send_event(partner, "partner_left", reason="disconnected")


def forward_message(player, text):
    text = text.replace("\r", " ").replace("\n", " ").strip()
    if not text:
        return
    with lock:
        room = player.room
        if room is None:
            send_event(player, "error", message="你還沒有配對到聊天對象")
            return
        send_event(other_player(room, player), "message", **{"from": player.username, "text": text[:MAX_MESSAGE_CHARS]})
    print(f"{YELLOW}[room {room.id}] {player.username}: {len(text)} chars{RESET}")


def handle_decision(player, choice):
    with lock:
        room = player.room
        if room is None or room.state != DECIDING or player in room.decisions:
            return
        if choice == "leave":
            partner = other_player(room, player)
            close_room(room)
            send_event(partner, "partner_left", reason="left")
            send_event(player, "left", reason="self")
        elif choice == "continue":
            room.decisions[player] = "continue"
            if len(room.decisions) == 2:
                # 兩個人都想繼續，換決定要不要換題目
                room.state = TOPIC_CHOICE
                room.deadline = time.time() + DECIDE_SECONDS
                for p in room.players:
                    send_event(p, "topic_choice", decide_seconds=DECIDE_SECONDS)
            else:
                # 不告訴先選的人對方選了什麼，等兩邊都選完才揭曉，避免互相影響
                send_event(player, "decision_wait", decide_seconds=max(1, int(room.deadline - time.time())))


def handle_topic_vote(player, choice):
    with lock:
        room = player.room
        if room is None or room.state != TOPIC_CHOICE or player in room.votes:
            return
        if choice not in ("new", "keep"):
            return
        room.votes[player] = choice
        if len(room.votes) == 2:
            resolve_votes(room)
        else:
            send_event(player, "topic_wait", decide_seconds=max(1, int(room.deadline - time.time())))


# ---------- 計時 ----------


def ticker():
    """每半秒檢查一次，哪個房間的時間到了。"""
    while True:
        time.sleep(0.5)
        try:
            now = time.time()
            with lock:
                for room in list(rooms.values()):
                    if now < room.deadline:
                        continue
                    if room.state == CHATTING:
                        enter_deciding(room)
                    elif room.state == DECIDING:
                        expire_decisions(room)
                    elif room.state == TOPIC_CHOICE:
                        resolve_votes(room)
        except Exception:
            traceback.print_exc()


# ---------- 連線處理 ----------


def handle_client(client_socket, addr):
    print(f"New connection from {addr}")
    buffer = ""
    outbox = queue.Queue(maxsize=MAX_PENDING_LINES)
    outboxes[client_socket] = outbox
    sender = threading.Thread(target=writer, args=(client_socket, outbox), daemon=True)
    sender.start()
    try:
        while True:
            data = client_socket.recv(4096)
            if not data:
                break
            buffer += data.decode("utf-8", errors="ignore")

            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                if not line.strip():
                    continue
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    print(f"Invalid JSON received: {line}")
                    continue
                if not isinstance(message, dict):
                    continue

                msg_type = message.get("type")
                player = players.get(client_socket)

                if msg_type == "find":
                    if player is None:
                        username = str(message.get("username", "")).strip()
                        if not username or len(username) > MAX_USERNAME_CHARS:
                            send_line(
                                client_socket,
                                json.dumps({"event": "error", "message": "使用者名稱不正確"}, ensure_ascii=False),
                            )
                            continue
                        player = Player(client_socket, username)
                        players[client_socket] = player
                    enqueue(player)
                elif player is None:
                    continue  # 還沒 find 過，其他動作都不處理
                elif msg_type == "message":
                    forward_message(player, str(message.get("text", "")))
                elif msg_type == "decision":
                    handle_decision(player, message.get("choice"))
                elif msg_type == "topic_vote":
                    handle_topic_vote(player, message.get("choice"))
                elif msg_type == "leave":
                    leave(player)

    except Exception as e:
        print(f"{RED}Exception in thread: {e}{RESET}")
        traceback.print_exc()
    finally:
        player = players.pop(client_socket, None)
        if player is not None:
            disconnect(player)
        outboxes.pop(client_socket, None)
        shutdown(client_socket)  # 讓卡在 sendall 的傳送執行緒能結束
        try:
            outbox.put_nowait(None)
        except queue.Full:
            pass  # 傳送執行緒會因 sendall 失敗而自行結束
        sender.join(timeout=1)
        client_socket.close()
        print(f"Connection closed: {addr}")


def serve():
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_socket.bind(("0.0.0.0", PORT))
    server_socket.listen()
    print(f"{GREEN}Chat server is listening on port {PORT}{RESET}")

    threading.Thread(target=ticker, daemon=True).start()
    try:
        while True:
            client_socket, addr = server_socket.accept()
            threading.Thread(target=handle_client, args=(client_socket, addr), daemon=True).start()
    except KeyboardInterrupt:
        print("Shutting down chat server...")
    finally:
        server_socket.close()


def main():
    conn = get_db_connection()
    print(f"{GREEN}Connected to the MySQL server successfully!{RESET}")
    TOPICS[:] = sync_topics(conn)
    conn.close()
    serve()


if __name__ == "__main__":
    main()
