$running = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'follow_rx000.py' }
foreach ($proc in $running) {
    Write-Output ("stopped " + $proc.ProcessId)
    Stop-Process -Id $proc.ProcessId -Force
}
Start-Sleep -Seconds 1
& "C:\Program Files\Python312\python.exe" -u C:\mom_trading\runtime\arm_follow.py
exit $LASTEXITCODE
