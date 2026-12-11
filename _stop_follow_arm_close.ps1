$follow = Get-ScheduledTask -TaskName "MomFollowRx000" -ErrorAction SilentlyContinue
if ($follow) {
    Disable-ScheduledTask -TaskName "MomFollowRx000" | Out-Null
    Write-Output ("follow task " + (Get-ScheduledTask -TaskName "MomFollowRx000").State)
} else {
    Write-Output "follow task not found"
}

function Stop-Followers {
    $running = Get-CimInstance Win32_Process | Where-Object {
        $_.CommandLine -match 'follow_rx000.py|boot_follow.py'
    }
    foreach ($proc in $running) {
        Write-Output ("stop " + $proc.ProcessId)
        Stop-Process -Id $proc.ProcessId -Force
    }
}

Stop-Followers
Start-Sleep -Seconds 3
Stop-Followers
$left = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'follow_rx000.py|boot_follow.py' }
if ($left) {
    $left | ForEach-Object { Write-Output ("still " + $_.ProcessId) }
} else {
    Write-Output "follower stopped"
}
if (Test-Path "C:\mom_trading\follow_rx000.py") {
    Write-Output "follow script kept"
}

Write-Output "cancel resting pb order"
& "C:\Program Files\Python312\python.exe" -u C:\mom_trading\close_pb_night.py --cancel-now
Write-Output ("cancel exit " + $LASTEXITCODE)
Start-Sleep -Seconds 2

& "C:\Program Files\Python312\python.exe" -u C:\mom_trading\_arm_close_pb.py
Start-Sleep -Seconds 2
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'close_pb_night.py' } | ForEach-Object {
    Write-Output ("close proc " + $_.ProcessId)
}

$python = "C:\Program Files\Python312\python.exe"
$action = New-ScheduledTaskAction -Execute $python -Argument "-u C:\mom_trading\close_pb_night.py" -WorkingDirectory "C:\mom_trading"
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date "2026-12-13 20:58:00")
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 20) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName "MomClosePb2701" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Output ("close task " + (Get-ScheduledTask -TaskName "MomClosePb2701").State)
