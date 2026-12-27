# Twiggy Genie — One-Command Windows Launcher
# Starts FastAPI Commerce API + Remote MCP Server (/mcp) on :8000
# and React 19 + Vite UI on :5173.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

Write-Host "Starting Twiggy Genie Commerce API + Remote MCP Server (/mcp) on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
$backend = Start-Process -FilePath "$Root\.venv\Scripts\python.exe" `
    -ArgumentList "-m", "uvicorn", "services.commerce.app.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $Root -PassThru

Start-Sleep -Seconds 2

Write-Host "Starting Twiggy Genie React UI on http://127.0.0.1:5173 ..." -ForegroundColor Green
$frontend = Start-Process -FilePath "npm" `
    -ArgumentList "run", "dev" `
    -WorkingDirectory "$Root\frontend" -PassThru

Write-Host ""
Write-Host "Twiggy Genie is LIVE:" -ForegroundColor Yellow
Write-Host "  Web App:      http://localhost:5173"
Write-Host "  Commerce API: http://127.0.0.1:8000/docs"
Write-Host "  MCP Endpoint: http://127.0.0.1:8000/mcp"
Write-Host ""
Write-Host "Press Ctrl+C to stop both services."

try {
    Wait-Process -Id $backend.Id, $frontend.Id
} finally {
    Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue
    Stop-Process -Id $frontend.Id -Force -ErrorAction SilentlyContinue
}
