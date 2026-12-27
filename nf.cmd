@echo off
setlocal
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
python -m novelforge.cli %*
