<#
  起一个带 DevTools 端口的 Chrome，供 browser-use 通过 CDP 接管。

  为什么需要它：这台机器上从 Python 进程里直接 CreateProcess 拉起的 Chrome 会立刻以
  0xC0000003 退出（PowerShell 的 Start-Process 走 ShellExecute 则正常），
  所以 Chrome 必须由外部脚本起，评测脚本用 --cdp-url 接管。

  用法：
    pwsh -File scripts/start_chrome.ps1 -Port 9335
    pwsh -File scripts/start_chrome.ps1 -Port 9335 -Stop
#>
param(
  [int]$Port = 9335,
  [switch]$Stop,
  [string]$UserDataDir = ""
)

$ErrorActionPreference = "Stop"
$chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"
if (-not (Test-Path -LiteralPath $chrome)) {
  Write-Error "找不到 Chrome：$chrome"
  exit 1
}

if ($Stop) {
  $listeners = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
    Where-Object { $_.LocalPort -eq $Port }
  if (-not $listeners) {
    Write-Host "端口 $Port 上没有 Chrome 在监听。"
    exit 0
  }
  foreach ($listener in $listeners) {
    Write-Host "停止 PID $($listener.OwningProcess)"
    Stop-Process -Id $listener.OwningProcess -Force -ErrorAction SilentlyContinue
  }
  exit 0
}

if (-not $UserDataDir) {
  $UserDataDir = Join-Path $env:TEMP ("browser-use-cdp-" + $Port)
}
New-Item -ItemType Directory -Force -Path (Join-Path $UserDataDir "profile") | Out-Null

$arguments = @(
  "--user-data-dir=$(Join-Path $UserDataDir 'profile')",
  "--remote-debugging-port=$Port",
  "--no-first-run",
  "--no-default-browser-check",
  "--headless=new",
  "--window-size=1440,900",
  "about:blank"
)

$process = Start-Process -FilePath $chrome -ArgumentList $arguments -PassThru
Start-Sleep -Seconds 5
if ($process.HasExited) {
  Write-Error "Chrome 启动失败，退出码 $($process.ExitCode)"
  exit 1
}

try {
  $version = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/json/version" -TimeoutSec 5
  Write-Host "Chrome 已就绪：$($version.Browser)"
  Write-Host "CDP：$($version.webSocketDebuggerUrl)"
  Write-Host "PID：$($process.Id)　用户目录：$UserDataDir"
  Write-Host "评测时加上：--cdp-url http://127.0.0.1:$Port"
} catch {
  Write-Error "Chrome 起来了但 CDP 端口 $Port 不通：$($_.Exception.Message)"
  exit 1
}
