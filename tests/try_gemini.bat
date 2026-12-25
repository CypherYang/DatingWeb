@echo off
chcp 65001 >nul
cd /d "%~dp0.."
docker compose cp tests/try_gemini.py ai:/tmp/try_gemini.py
docker compose exec -T ai python /tmp/try_gemini.py
pause
