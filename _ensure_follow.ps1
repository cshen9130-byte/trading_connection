$running = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'follow_rx000.py' }
if ($running) {
    $running | ForEach-Object { Write-Output ("running " + $_.ProcessId) }
    exit 0
}
Write-Output "follower down, starting"
& "C:\Program Files\Python312\python.exe" -u C:\mom_trading\runtime\arm_follow.py
exit $LASTEXITCODE
