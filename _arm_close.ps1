Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*quant_service.py*' } | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force
    Write-Output ("stopped quant " + $_.ProcessId)
}
Start-Sleep -Seconds 2
& "C:\Program Files\Python312\python.exe" -u C:\mom_trading\_arm_close.py
if ($LASTEXITCODE -ne 0) {
    Write-Output "arm failed"
    exit 1
}
Start-ScheduledTask -TaskName MomQuantService
Start-Sleep -Seconds 3
$task = Get-ScheduledTask -TaskName MomQuantService
Write-Output ("task " + $task.State)
$runs = Invoke-RestMethod http://127.0.0.1:8771/api/runs
foreach ($run in $runs.runs) {
    if ($run.id -eq "rx000-follow") {
        Write-Output ($run.id + " status=" + $run.status + " open=" + $run.open_state + " close=" + $run.close_state + " " + $run.message)
    }
}
