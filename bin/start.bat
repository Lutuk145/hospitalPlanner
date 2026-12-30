@echo off
rem Starts the hospital shift planner. Author: Lukas Knejzlik
chcp 65001 >nul
cd /d "%~dp0.."
where py >nul 2>nul
if errorlevel 1 (python src\main.py %*) else (py -3 src\main.py %*)
if errorlevel 1 pause
