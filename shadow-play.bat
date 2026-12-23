@echo off
cd /d "%~dp0"
py -3 shadow_play.py
if errorlevel 1 pause
