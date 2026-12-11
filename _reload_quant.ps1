Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*quant_service.py*' } | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force
    Write-Output ("stopped quant " + $_.ProcessId)
}
Start-Sleep -Seconds 2
Start-ScheduledTask -TaskName MomQuantService
Start-Sleep -Seconds 3
$task = Get-ScheduledTask -TaskName MomQuantService
Write-Output ("task " + $task.State)
$health = Invoke-RestMethod http://127.0.0.1:8771/api/health
Write-Output ("host=" + $health.host)
$runs = Invoke-RestMethod http://127.0.0.1:8771/api/runs
foreach ($run in $runs.runs) {
    Write-Output ($run.id + " open=" + $run.open_state + " close=" + $run.close_state + " ticks=" + $run.ticks + " " + $run.message)
}
