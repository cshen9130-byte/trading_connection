# Keep the follow-strategy service up across crashes and logons.
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
if (-not (Test-Path $python)) {
  $python = "python"
}
Set-Location $root
while ($true) {
  $up = $false
  try {
    $response = Invoke-WebRequest -Uri "http://127.0.0.1:8771/api/health" -TimeoutSec 2 -UseBasicParsing
    if ($response.Content -match '"service":\s*"quant"') {
      $up = $true
    }
  } catch {
    $up = $false
  }
  if (-not $up) {
    & $python -u (Join-Path $root "quant_service.py")
  }
  Start-Sleep -Seconds 3
}
