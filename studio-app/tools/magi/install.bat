@echo off
rem Install Magi v2 outside Recap Studio, as its own project. Double-click or run:
rem     install.bat [--dir D:\magi] [--device cuda]
rem Any Python 3.11+ on PATH works — the Magi environment it builds is separate from everything.
python "%~dp0install.py" %*
pause
