@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting NovelForge Web Studio at http://127.0.0.1:8765 ...
start "" "http://127.0.0.1:8765"
call "%~dp0nf.cmd" serve --projects-root "%~dp0projects" --port 8765
pause
