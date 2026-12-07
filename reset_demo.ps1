# 一键重置演示数据：停服务 → 备份并删除数据库 → 重新播种 → 起服务
# 用法（在仓库根目录）： .\reset_demo.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root ".venv\Scripts\python.exe"
$db = Join-Path $root "instance\salon.sqlite3"

Write-Host "[1/4] 停止占用 5000 端口的服务"
$listener = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    Stop-Process -Id $listener.OwningProcess -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
    Write-Host "      已停止 pid $($listener.OwningProcess)"
} else {
    Write-Host "      没有在跑的服务"
}

Write-Host "[2/4] 备份并删除旧数据库"
if (Test-Path $db) {
    $backup = Join-Path $root "instance\salon.backup.sqlite3"
    Copy-Item $db $backup -Force
    Remove-Item $db -Force
    Write-Host "      旧库已备份到 instance\salon.backup.sqlite3"
} else {
    Write-Host "      没有旧库"
}

Write-Host "[3/4] 重新播种"
Push-Location $root
try {
    & $python -m flask --app app seed
} finally {
    Pop-Location
}

Write-Host "[4/4] 启动服务"
Start-Process -FilePath $python -ArgumentList "-m","flask","--app","app","run","--host","0.0.0.0","--port","5000" -WorkingDirectory $root -WindowStyle Hidden
Start-Sleep -Seconds 8

$ip = (Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
    Select-Object -First 1).IPAddress
Write-Host ""
Write-Host "本机:     http://127.0.0.1:5000"
if ($ip) { Write-Host "局域网:   http://${ip}:5000" }
Write-Host "管理员:   admin@example.com / SalonDemo123!"
Write-Host "顾客:     customer1@example.com / SalonDemo123!"
Write-Host "发型师:   stylist1@example.com / SalonDemo123!"