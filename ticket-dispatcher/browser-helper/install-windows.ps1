param(
    [string]$LogPath = (Join-Path $env:TEMP "ticket-bili-helper-install.log")
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "Continue"
$transcriptStarted = $false
$exitCode = 0

try {
    try {
        Start-Transcript -Path $LogPath -Append -Force | Out-Null
        $transcriptStarted = $true
    } catch {
        Add-Content -Path $LogPath -Value "无法启动 PowerShell Transcript，将继续安装：$($_.Exception.Message)"
    }

    $sourceDir = Split-Path -Parent $MyInvocation.MyCommand.Path
    $installDir = Join-Path $env:LOCALAPPDATA "TicketBiliHelper"
    $venvDir = Join-Path $installDir ".venv"
    $helperScript = Join-Path $installDir "helper.py"

    Write-Host "[1/5] 正在检查 Python..." -ForegroundColor Cyan
    $pythonCommand = Get-Command py -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        & py -3 -c "import sys; assert sys.version_info >= (3, 10)"
        if ($LASTEXITCODE -ne 0) { throw "需要 Python 3.10 或更高版本" }
        $pythonLauncher = "py"
        $pythonArgs = @("-3")
    } else {
        $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
        if (-not $pythonCommand) {
            throw "未找到 Python。请先安装 Python 3.10 或更高版本，并在安装时勾选 Add Python to PATH。下载地址：https://www.python.org/downloads/windows/"
        }
        & python -c "import sys; assert sys.version_info >= (3, 10)"
        if ($LASTEXITCODE -ne 0) { throw "需要 Python 3.10 或更高版本" }
        $pythonLauncher = "python"
        $pythonArgs = @()
    }

    Write-Host "[2/5] 正在创建安装目录..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Path $installDir -Force | Out-Null
    Copy-Item (Join-Path $sourceDir "helper.py") $helperScript -Force
    Copy-Item (Join-Path $sourceDir "requirements.txt") (Join-Path $installDir "requirements.txt") -Force

    Write-Host "[3/5] 正在创建独立 Python 环境..." -ForegroundColor Cyan
    if (-not (Test-Path (Join-Path $venvDir "Scripts\python.exe"))) {
        & $pythonLauncher @pythonArgs -m venv $venvDir
        if ($LASTEXITCODE -ne 0) { throw "创建 Python 独立环境失败" }
    }
    $venvPython = Join-Path $venvDir "Scripts\python.exe"
    $venvPythonw = Join-Path $venvDir "Scripts\pythonw.exe"
    if (-not (Test-Path $venvPython)) { throw "Python 独立环境不完整，请删除 $venvDir 后重试" }

    Write-Host "[4/5] 正在安装浏览器组件，这一步可能需要数分钟..." -ForegroundColor Cyan
    & $venvPython -m pip install --disable-pip-version-check --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "升级 pip 失败，请检查网络连接" }
    & $venvPython -m pip install --disable-pip-version-check -r (Join-Path $installDir "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "安装 Playwright 失败，请检查网络连接" }
    & $venvPython -m playwright install chromium
    if ($LASTEXITCODE -ne 0) { throw "下载 Chromium 失败，请检查网络连接后重试" }

    Write-Host "[5/5] 正在注册网页启动协议..." -ForegroundColor Cyan
    $protocolPath = "HKCU:\Software\Classes\ticket-bili"
    $commandPath = Join-Path $protocolPath "shell\open\command"
    New-Item -Path $protocolPath -Force | Out-Null
    Set-Item -Path $protocolPath -Value "URL:Ticket Bilibili Helper Protocol"
    New-ItemProperty -Path $protocolPath -Name "URL Protocol" -Value "" -PropertyType String -Force | Out-Null
    New-Item -Path $commandPath -Force | Out-Null
    $openCommand = '"{0}" "{1}" "%1"' -f $venvPythonw, $helperScript
    Set-Item -Path $commandPath -Value $openCommand

    Write-Host "安装完成。现在可以返回账号管理页面使用浏览器图标。" -ForegroundColor Green
} catch {
    $exitCode = 1
    $detail = ($_ | Format-List * -Force | Out-String)
    try { Add-Content -Path $LogPath -Value $detail } catch { }
    Write-Host "安装失败：$($_.Exception.Message)" -ForegroundColor Red
    Write-Host "完整错误已写入：$LogPath" -ForegroundColor Yellow
} finally {
    if ($transcriptStarted) {
        try { Stop-Transcript | Out-Null } catch { }
    }
}

exit $exitCode
