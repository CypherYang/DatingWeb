FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /app

# 只用標準函式庫，不需要安裝套件；只複製程式，避免把 .env 的金鑰包進映像檔
COPY ai_proxy.py .

CMD ["python", "ai_proxy.py"]
