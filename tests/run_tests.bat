@echo off
cd /d "%~dp0.."
echo Stopping the normal version...
docker compose down
set FILES=-p dwtest -f docker-compose.yml -f docker-compose.override.yml -f tests/docker-compose.test.yml
docker compose %FILES% up -d --build web
docker compose %FILES% run --rm tests
docker compose %FILES% down -v
echo.
echo Done. Start the normal version again with: docker compose up -d
pause
