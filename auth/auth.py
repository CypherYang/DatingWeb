#功能：客戶端可以註冊帳號和登入，並且能同時服務多個客戶端連線。
import socket
import threading
import json
import os
import bcrypt#密碼雜湊套件
import pymysql#Python 連接 MySQL 的驅動套件
from dotenv import load_dotenv

load_dotenv()#讀取同目錄下的 .env

PORT = 8080
GREEN = "\033[32m"
RED = "\033[31m"
RESET = "\033[0m"

#資料庫連線函式
def get_db_connection():
    return pymysql.connect(
        #host/user/password/database 全部來自環境變數
        host=os.getenv("DATABASE_HOST"),
        user=os.getenv("DATABASE_USER"),
        password=os.getenv("DATABASE_PASSWORD"),
        database=os.getenv("DATABASE_NAME"),
        autocommit=True,#每次 SQL 執行後自動提交 不用手動執行
    )

#建表函式 init_tables
def init_tables(conn):
    #cur.execute()SQL指令送到db執行 執行結果要由cur.fetchone 來拿
    with conn.cursor() as cur:#conn.cursor()：從資料庫連線（connection）建立一個游標物件，用來執行 SQL 指令
        cur.execute("SHOW TABLES LIKE 'users';")#LIKE 'users'：篩選出名稱符合 'users' 的資料表
        if cur.fetchone() is None:#若不存在就建立 users 表
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INT PRIMARY KEY AUTO_INCREMENT,
                    username VARCHAR(255) COLLATE utf8mb4_0900_bin NOT NULL UNIQUE,
                    password_hash VARCHAR(255)
                );
                """
            )
            print(f"{GREEN}Users table created successfully!{RESET}")
        else:
            print(f"{GREEN}Users table already exists!{RESET}")
            migrate_username(cur)


#舊資料表沒有 UNIQUE：補上，並改成逐字比對（和聊天伺服器判斷「同一人」的方式一致）
def migrate_username(cur):
    cur.execute("SHOW INDEX FROM users WHERE Column_name = 'username' AND Non_unique = 0;")
    if cur.fetchone() is not None:
        return
    cur.execute("SELECT 1 FROM users GROUP BY username COLLATE utf8mb4_0900_bin HAVING COUNT(*) > 1;")
    if cur.fetchone() is not None:
        raise SystemExit("users 資料表有重複帳號，請先手動刪除重複的資料再啟動")
    cur.execute(
        "ALTER TABLE users MODIFY username VARCHAR(255) COLLATE utf8mb4_0900_bin NOT NULL, "
        "ADD UNIQUE KEY uq_username (username);"
    )
    print(f"{GREEN}Users table migrated: username is now unique.{RESET}")

#密碼雜湊函式
#bcrypt 是單向的：算得出雜湊值，但沒辦法從雜湊值反推回原始密碼。
#gensalt() 每次產生不同的 salt，所以兩個人用同樣的密碼，存進資料庫的值也不一樣。
def hash_password(password):
    #bcrypt 只看前 72 個 byte，超過的部分直接截掉，避免套件丟出例外
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


#驗證輸入的密碼是否符合資料庫裡存的雜湊值
def verify_password(password, stored_hash):
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], stored_hash.encode("utf-8"))
    except ValueError:
        #資料庫裡的值不是合法的 bcrypt 雜湊（例如舊版留下的明文），一律當作驗證失敗
        return False


#使用者查詢/新增輔助函式
def username_exists(conn, username):
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM users WHERE username = %s;", (username,))
        (count,) = cur.fetchone()#解構賦值，把查詢結果的第一欄取出成 count
        return count > 0

#依 username 查出資料庫中儲存的密碼雜湊值
def get_stored_hash(conn, username):
    with conn.cursor() as cur:
        cur.execute("SELECT password_hash FROM users WHERE username = %s;", (username,))
        row = cur.fetchone()
        return row[0] if row else ""

#新使用者寫入資料庫，密碼一律先雜湊，明文不會離開這個函式
def insert_user(conn, username, password):
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (username, password_hash) VALUES (%s, %s);",
                (username, hash_password(password)),
            )
    except pymysql.err.IntegrityError:  #兩個人同時註冊同一個名字，後到的會走到這裡
        return False
    return True

#傳送資料給客戶端
def send_line(conn_socket, text):
    conn_socket.sendall((text + "\n").encode("utf-8"))

#處理每個客戶端連線
def handle_client(client_socket, addr):
    print(f"New connection from {addr}")#函式會在獨立執行緒中執行
    db_conn = get_db_connection()#在main裡面有thread建立一條資料庫連線
    buffer = ""
    try:
        while True:
            data = client_socket.recv(4096)#最多讀 4096 bytes
            if not data:#對方已經關閉連線
                break
            #先把資料收下來再處理,避免TCP沒傳完就開始處理
            buffer += data.decode("utf-8", errors="ignore")#收到的 bytes 解碼成字串（遇到無法解碼的字元直接忽略），累加進 buffer
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)#只要 buffer 裡還有換行符號，就代表至少有一行完整訊息
                if not line.strip():
                    continue
                try:
                    message = json.loads(line)#JSON=>dict
                except json.JSONDecodeError:
                    print(f"Invalid JSON received: {line}")
                    continue

                msg_type = message.get("type")#訊息的 "type" 欄位，用來決定要做什麼動作（register / login / message）

                if msg_type == "register":
                    username = message.get("username", "")
                    password = message.get("password", "")
                    if username_exists(db_conn, username):
                        send_line(client_socket, "使用者已存在，請重新註冊")
                    else:
                        if insert_user(db_conn, username, password):
                            send_line(client_socket, f"使用者 {username} 註冊成功!")
                        else:
                            send_line(client_socket, "使用者已存在，請重新註冊")

                elif msg_type == "login":
                    username = message.get("username", "")
                    password = message.get("password", "")
                    stored_hash = get_stored_hash(db_conn, username)
                    if not stored_hash:
                        # 帳號不存在時也要回覆，否則客戶端會一直等不到回應而卡住
                        print("Error retrieving stored password hash")
                        send_line(client_socket, "帳號或密碼錯誤!")
                        continue
                    if verify_password(password, stored_hash):
                        send_line(client_socket, "登入成功")
                    else:
                        send_line(client_socket, "帳號或密碼錯誤!")

                elif msg_type == "message":
                    print("message received")

    except Exception as e:
        print(f"Exception in thread: {e}")
    finally:
        client_socket.close()
        db_conn.close()
        print(f"Connection closed: {addr}")


def main():
    init_conn = get_db_connection()
    print(f"{GREEN}Connected to the MySQL server successfully!{RESET}")
    init_tables(init_conn)
    init_conn.close()

    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)#建立一個 TCP 參數(IPv4 , TCP)
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)#設定 socket 參數(socket 這一層,允許重複使用位址)
    server_socket.bind(("0.0.0.0", PORT))#socket 綁定(ip,特定port)
    server_socket.listen()#開始監聽

    print(f"{GREEN}Auth server is listening on port {PORT}{RESET}")

    try:
        while True:
            client_socket, addr = server_socket.accept()
            thread = threading.Thread(#daemon 執行緒去執行 handle_client
                target=handle_client,#是把「函式本身」當成一個物件傳進去
                args=(client_socket, addr),
                daemon=True,#主程式（main()）結束時，這條執行緒會被直接強制砍掉
            )# 等同於執行緒啟動後，會呼叫：handle_client(client_socket, addr)
            thread.start()
    except KeyboardInterrupt:
        print("Shutting down auth server...")
    finally:
        server_socket.close()


if __name__ == "__main__":
    main()
