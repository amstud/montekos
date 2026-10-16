@echo off
setlocal
cd /d "%~dp0"
echo Installation de Montek OS...
echo.

if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
  if errorlevel 1 goto broken_venv
  goto dependencies
)

set "MONTEK_PYTHON="
call :probe "python"
if defined MONTEK_PYTHON goto python_found
call :probe "py -3"
if defined MONTEK_PYTHON goto python_found
call :probe "python3"
if not defined MONTEK_PYTHON goto no_python

:python_found
echo Python detecte : %MONTEK_PYTHON%
%MONTEK_PYTHON% --version
echo Creation de l'environnement local...
%MONTEK_PYTHON% -m venv .venv
if errorlevel 1 goto venv_failure

:dependencies
echo.
echo Installation des dependances...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto dependency_failure
echo.
echo Installation terminee. Ouvrez lancer.bat.
pause
exit /b 0

:no_python
echo Python 3.10 ou plus n'a pas pu etre execute.
echo Le script a essaye python, py -3 et python3.
echo Fermez cette fenetre, ouvrez un nouveau terminal et essayez : python --version
echo Si cela ouvre le Store, verifiez les alias d'execution des applications Windows.
echo Vous pouvez aussi lancer Python depuis le menu Demarrer pour terminer son installation.
pause
exit /b 1

:probe
%~1 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "MONTEK_PYTHON=%~1"
exit /b 0

:broken_venv
echo L'environnement .venv existant ne fonctionne plus.
echo Renommez seulement le dossier .venv, puis relancez installer.bat.
echo Conservez le dossier instance : il contient vos donnees.
pause
exit /b 1

:venv_failure
echo Python a ete trouve, mais la creation de .venv a echoue.
echo Consultez le message affiche ci-dessus.
echo Verifiez que le ZIP est entierement extrait dans un dossier accessible.
pause
exit /b 1

:dependency_failure
echo Python fonctionne, mais les dependances n'ont pas pu etre installees.
echo Consultez le message affiche ci-dessus et verifiez votre connexion Internet.
pause
exit /b 1
