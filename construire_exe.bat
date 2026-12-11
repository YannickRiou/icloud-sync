@echo off
rem Construit dist\AlbumsiCloud.exe (un seul fichier, sans Python requis pour l'utiliser).
rem Le dossier de travail est place dans un chemin court : le dossier du projet peut etre trop profond.
setlocal
set "BASE=%LOCALAPPDATA%\AlbumsiCloud"
set "PYTHON=%BASE%\venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo L'application n'est pas installee. Lancez d'abord installer.bat
    pause
    exit /b 1
)

"%PYTHON%" -m pip install --disable-pip-version-check pyinstaller==6.22.3 || goto :erreur
cd /d "%~dp0"
"%PYTHON%" -m PyInstaller --noconfirm --workpath "%BASE%\build" --distpath "%~dp0dist" albums_icloud.spec || goto :erreur

echo.
echo Termine : dist\AlbumsiCloud.exe
pause
exit /b 0

:erreur
echo.
echo La construction a echoue. Voir le message ci-dessus.
pause
exit /b 1
