# web 容器啟動時執行：先把這個資料夾裡的 ai_draft.html（草稿樣式）、
# slash_menu.html（/ 選單）和 theme.html（配色）加進網頁，再啟動原本的 gateway.py。
# 改到的只有容器裡的那一份，專案資料夾裡的 web/static/index.html 不會變。

import os
import sys
from pathlib import Path

WEB_DIR = Path(os.getenv("WEB_DIR", "/app"))
page = WEB_DIR / "static" / "index.html"
original = WEB_DIR / "index.original.html"
addon = "".join(p.read_text(encoding="utf-8") for p in sorted(Path(__file__).parent.glob("*.html")))

if not original.exists():  # 先留一份原稿，重新啟動時才不會重複加入
    original.write_bytes(page.read_bytes())
html = original.read_text(encoding="utf-8")

# 大廳的說明寫死「先聊 10 分鐘」，改成實際設定的時間
seconds = int(os.getenv("CHAT_SECONDS", "600"))
duration = f"{seconds // 60} 分鐘" if seconds % 60 == 0 else f"{seconds} 秒"
html = html.replace("先聊 10 分鐘", f"先聊 {duration}")

page.write_text(html.replace("</body>", addon + "</body>"), encoding="utf-8")

os.chdir(WEB_DIR)
os.execv(sys.executable, [sys.executable, "gateway.py"])
