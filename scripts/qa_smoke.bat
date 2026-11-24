@echo off
echo === DirectTrans QA smoke ===
cd /d "%~dp0.."
set QT_QPA_PLATFORM=offscreen
uv run --python 3.11 --with-requirements requirements.txt --with pytest pytest -q
if errorlevel 1 exit /b 1
uv run --python 3.11 --with-requirements requirements.txt python -m unittest discover -s tests -q
if errorlevel 1 exit /b 1
for /f "delims=" %%V in ('uv run --python 3.11 --with-requirements requirements.txt python scripts/print_app_version.py') do set "APP_VERSION=%%V"
if exist dist\DirectTrans_v%APP_VERSION%.exe (echo EXE present: dist\DirectTrans_v%APP_VERSION%.exe) else (echo WARN: run build.bat for exe)
exit /b 0
