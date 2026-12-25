# Keep the live Ronghang book reader running on the trading server.
$python = "C:\Program Files\Python312\python.exe"
$action = New-ScheduledTaskAction -Execute $python -Argument "-u C:\mom_trading\live_book_service.py" -WorkingDirectory "C:\mom_trading"
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = "PT1M"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 10 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName "MomLiveBook" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName "MomLiveBook"
Get-ScheduledTask -TaskName "MomLiveBook" | ForEach-Object { $_.TaskName + " " + $_.State }
