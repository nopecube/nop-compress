@echo off
rem SPDX-License-Identifier: GPL-3.0-only
python "%~dp0nop.py" %*
exit /b %errorlevel%
