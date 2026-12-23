@echo off
:: One-time setup: runs setup.ps1 (Python environment, packages, the Kokoro voice model).
:: Double-click this file — Windows won't run a .ps1 on a double-click, it opens it in an editor.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
pause
