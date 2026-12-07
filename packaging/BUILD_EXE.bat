@echo off
title Build CodeForge Studio Standalone Desktop App
cd /d "%~dp0.."
python packaging\build_desktop.py
pause
