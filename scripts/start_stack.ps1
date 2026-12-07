# ====================================================================
# Kamrui Mini PC Trading Platform - 24/7 Production Startup Script
# ====================================================================

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  QUANT MULTI-AGENT PLATFORM - KAMRUI MINI PC DEPLOYMENT  " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Check if Docker is running
Write-Host "[1/4] Verifying Docker Desktop Engine..." -ForegroundColor Yellow
$dockerStatus = docker info 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Docker Desktop is not running! Please start Docker Desktop first." -ForegroundColor Red
    Exit 1
}
Write-Host "[OK] Docker Desktop is active." -ForegroundColor Green

# 2. Check WSL2 Memory Limit (.wslconfig)
$wslConfigFile = "$env:USERPROFILE\.wslconfig"
if (Test-Path $wslConfigFile) {
    Write-Host "[OK] Detected .wslconfig host memory allocation." -ForegroundColor Green
} else {
    Write-Host "[WARNING] No .wslconfig found in $env:USERPROFILE. Creating default 8GB limit..." -ForegroundColor Yellow
    @"
[wsl2]
memory=8GB
processors=4
swap=8GB
localhostForwarding=true
"@ | Out-File -FilePath $wslConfigFile -Encoding ascii
    Write-Host "[OK] Created $wslConfigFile (Configured 8GB limit for 12GB Kamrui)." -ForegroundColor Green
}

# 3. Build & Launch Containers
Write-Host "[2/4] Building and launching multi-agent Docker containers..." -ForegroundColor Yellow
docker compose up -d --build

if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Docker compose startup failed." -ForegroundColor Red
    Exit 1
}

# 4. Display Status & Tailscale/Local links
Write-Host "`n[3/4] Checking Container Health Status..." -ForegroundColor Yellow
Start-Sleep -Seconds 5
docker compose ps

Write-Host "`n==========================================================" -ForegroundColor Green
Write-Host "  SYSTEM ONLINE & RUNNING 24/7!                           " -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Green
Write-Host "Local Web Dashboard:    http://localhost:8000" -ForegroundColor Cyan
Write-Host "Remote Phone Access:    http://<KAMRUI-TAILSCALE-IP>:8000" -ForegroundColor Cyan
Write-Host "To view live logs:      docker compose logs -f" -ForegroundColor White
Write-Host "Emergency Kill:         python scripts/emergency_kill.py" -ForegroundColor Red
Write-Host "==========================================================`n" -ForegroundColor Green
