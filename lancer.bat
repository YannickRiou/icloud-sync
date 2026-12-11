@echo off
set "PYTHONW=%LOCALAPPDATA%\AlbumsiCloud\venv\Scripts\pythonw.exe"
if not exist "%PYTHONW%" (
    echo L'application n'est pas installee. Lancez d'abord installer.bat
    pause
    exit /b 1
)
start "" "%PYTHONW%" "%~dp0albums_icloud.pyw"
