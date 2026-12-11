Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'close_pb_night.py' } | ForEach-Object {
    Write-Output ("stop " + $_.ProcessId)
    Stop-Process -Id $_.ProcessId -Force
}
Start-Sleep -Seconds 1

$python = "C:\Program Files\Python312\python.exe"
$action = New-ScheduledTaskAction -Execute $python -Argument "-u C:\mom_trading\close_pb_night.py" -WorkingDirectory "C:\mom_trading"
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date "2026-12-11 20:58:00")
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 20) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName "MomClosePb2701" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
$info = Get-ScheduledTaskInfo -TaskName "MomClosePb2701"
Write-Output ("close task next " + $info.NextRunTime)

& $python -u C:\mom_trading\_arm_close_pb.py
Start-Sleep -Seconds 2
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'close_pb_night.py' } | ForEach-Object {
    Write-Output ("close proc " + $_.ProcessId)
}
Get-Content C:\mom_trading\close_pb_night.log -Tail 4
