# Keep quant_service running on this machine across reboots.
# The desk does not run this process. It only reaches it through SSH.
$python = "C:\Program Files\Python312\python.exe"
$action = New-ScheduledTaskAction -Execute $python -Argument "-u C:\mom_trading\quant_service.py" -WorkingDirectory "C:\mom_trading"
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = "PT1M"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName "MomQuantService" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName "MomQuantService"
Get-ScheduledTask -TaskName "MomQuantService" | ForEach-Object { $_.TaskName + " " + $_.State }
