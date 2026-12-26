@echo off
chcp 65001 >nul
title Aero Launcher
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 (
    py -3 launcher.py
    if errorlevel 1 goto fail
    goto end
)

where python >nul 2>nul
if not errorlevel 1 (
    python launcher.py
    if errorlevel 1 goto fail
    goto end
)

echo.
echo Python 3 не найден.
echo Установи Python с https://www.python.org/downloads/
echo При установке отметь галочку "Add python.exe to PATH", затем запусти этот файл снова.
echo.
pause
goto end

:fail
echo.
echo Лаунчер завершился с ошибкой. Посмотри сообщение выше.
echo.
pause

:end
