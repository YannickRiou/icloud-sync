@echo off
rem Installe les dependances dans un environnement Python dedie.
rem Le venv est place dans un chemin court : certains paquets depassent
rem la limite de longueur de chemin de Windows s'il est cree plus profond.
setlocal
set "VENV=%LOCALAPPDATA%\AlbumsiCloud\venv"

python --version >nul 2>&1
if errorlevel 1 (
    echo Python est introuvable. Installez Python 3.11 ou plus recent depuis https://www.python.org/downloads/
    echo en cochant "Add python.exe to PATH", puis relancez ce script.
    pause
    exit /b 1
)

python -m venv "%VENV%" || goto :erreur
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r "%~dp0requirements.txt" || goto :erreur

echo.
echo Installation terminee. Lancez l'application avec lancer.bat
pause
exit /b 0

:erreur
echo.
echo L'installation a echoue. Voir le message ci-dessus.
pause
exit /b 1
