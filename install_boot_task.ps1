$python = "C:\Program Files\Python312\python.exe"
$action = New-ScheduledTaskAction -Execute $python -Argument "-u C:\mom_trading\boot_follow.py" -WorkingDirectory "C:\mom_trading"
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = "PT1M"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName "MomFollowRx000" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Get-ScheduledTask -TaskName "MomFollowRx000" | ForEach-Object { $_.TaskName + " " + $_.State }
Get-ScheduledTaskInfo -TaskName "MomFollowRx000" | Out-Null
(Get-ScheduledTask -TaskName "MomFollowRx000").Triggers | ForEach-Object { $_.CimClass.CimClassName }
(Get-ScheduledTask -TaskName "MomFollowRx000").Actions | ForEach-Object { $_.Execute + " " + $_.Arguments }
(Get-ScheduledTask -TaskName "MomFollowRx000").Settings | ForEach-Object { "limit=" + $_.ExecutionTimeLimit + " restart=" + $_.RestartCount }
