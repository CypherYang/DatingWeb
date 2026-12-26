"""用真實的 Gemini 試 10 組輸入，由人檢查草稿有沒有編造。

先用 docker compose up -d --build 啟動，再雙擊 try_gemini.bat。
"""
import os
import sys
import time

sys.path.insert(0, os.getcwd())  # 容器裡的 /app，ai_proxy.py 在這裡
import ai_proxy

TOPIC = "旅行真的會改變一個人嗎？你有沒有因為某趟旅行而改變想法？"
CASES = [  # 最近的對話、前文、關鍵字、語氣
    ([], "", "花蓮 爬山 開心", "反問他"),
    ([], "", "不同意 旅行只是放鬆", "委婉一點"),
    ([], "", "打工 很累", "可愛一點，加顏文字"),
    ([], "", "", "可愛一點"),
    ([], "", "", "介紹我自己"),
    ([], "今天去爬山", "", ""),
    (["對方：你上次旅行去哪裡？"], "", "花蓮 爬山", "輕鬆一點"),
    (["對方：你上次旅行去哪裡？"], "", "", "開心"),
    (["我：我上個月去花蓮爬山", "對方：哇，好玩嗎？"], "", "很累 但值得", ""),
    (["對方：我超怕水，從來不去海邊"], "", "", "反問他"),
]

for number, (history, prefix, keywords, tone) in enumerate(CASES, 1):
    if number > 1:
        time.sleep(5)  # 免費額度有每分鐘的次數限制
    print(f"{number}. {' / '.join(history) or '沒有對話'}")
    print(f"   前文：{prefix or '無'}｜關鍵字：{keywords or '無'}｜語氣：{tone or '無'}")
    start = time.monotonic()
    try:
        draft = ai_proxy.ask_gemini(prefix, tone, keywords, TOPIC, history).translate({0x27E6: "[", 0x27E7: "]"})
    except Exception as e:
        draft = f"失敗：{e}"
    print(f"   草稿：{draft}（{time.monotonic() - start:.1f} 秒）\n", flush=True)

print("請逐句檢查：草稿裡關於自己的事，是不是都在前文、關鍵字、語氣或「我」說過的話裡？")
