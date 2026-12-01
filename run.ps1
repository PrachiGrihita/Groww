# GrowwChatbot helper (PowerShell)
# Usage: .\run.ps1 install | dev | load | chunk | index | ask "..." | test | demo

param(
    [Parameter(Position = 0)]
    [string]$Command = "dev",
    [Parameter(Position = 1, ValueFromRemainingArguments = $true)]
    [string[]]$Args
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

switch ($Command) {
    "install" {
        if (-not (Test-Path ".venv")) { python -m venv .venv }
        & .\.venv\Scripts\python.exe -m pip install --upgrade pip
        & .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    }
    "dev" {
        & $Python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
    }
    "load" {
        & $Python -m app.stages.loader --dump
    }
    "chunk" {
        & $Python -m app.stages.chunker
    }
    "index" {
        & $Python scripts\build_index.py --rebuild
    }
    "ask" {
        & $Python -m app.pipeline @Args
    }
    "test" {
        & $Python -m pytest -q
    }
    "demo" {
        & $Python scripts\demo_pass.py
    }
    default {
        Write-Host "Unknown command '$Command'. Use: install | dev | load | chunk | index | ask | test | demo"
    }
}
