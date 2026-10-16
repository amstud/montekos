@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Lancez installer.bat avant de demarrer l'application.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -c "import flask, qrcode, PIL, pillow_heif, zeroconf, cryptography, tzdata, numpy, onnxruntime" >nul 2>&1
if errorlevel 1 (
  echo Des dependances manquent ou ne fonctionnent plus. Relancez installer.bat.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" launcher.py %*
set "launch_exit=%errorlevel%"
if not "%launch_exit%"=="0" (
  echo.
  echo Le demarrage a echoue. Consultez le message ci-dessus.
  pause
)
exit /b %launch_exit%
