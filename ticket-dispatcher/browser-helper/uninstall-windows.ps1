$ErrorActionPreference = "Stop"
Remove-Item "HKCU:\Software\Classes\ticket-bili" -Recurse -Force -ErrorAction SilentlyContinue
$installDir = Join-Path $env:LOCALAPPDATA "TicketBiliHelper"
Remove-Item $installDir -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "Bilibili 本机浏览器助手已卸载。" -ForegroundColor Green
