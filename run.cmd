@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  python -m venv .venv
)

set "PY=.venv\Scripts\python.exe"
set "CMD=%~1"
if "%CMD%"=="" set "CMD=dev"

if /I "%CMD%"=="install" goto :install
if /I "%CMD%"=="dev" goto :dev
if /I "%CMD%"=="load" goto :load
if /I "%CMD%"=="chunk" goto :chunk
if /I "%CMD%"=="index" goto :index
if /I "%CMD%"=="ask" goto :ask
if /I "%CMD%"=="test" goto :test
if /I "%CMD%"=="demo" goto :demo

echo Unknown command "%CMD%". Use: install ^| dev ^| load ^| chunk ^| index ^| ask ^| test ^| demo
goto :eof

:install
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r requirements.txt
goto :eof

:dev
"%PY%" -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
goto :eof

:load
"%PY%" -m app.stages.loader --dump
goto :eof

:chunk
"%PY%" -m app.stages.chunker
goto :eof

:index
"%PY%" scripts\build_index.py --rebuild
goto :eof

:test
"%PY%" -m pytest -q
goto :eof

:demo
"%PY%" scripts\demo_pass.py
goto :eof

:ask
shift
set "ARGS="
:ask_loop
if "%~1"=="" goto :ask_run
set "ARGS=%ARGS% "%~1""
shift
goto :ask_loop
:ask_run
"%PY%" -m app.pipeline %ARGS%
goto :eof
