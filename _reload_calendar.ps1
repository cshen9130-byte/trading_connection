$python = "C:\Program Files\Python312\python.exe"
& $python -c "import sys; sys.path.insert(0, r'C:\mom_trading'); import follow_rx000 as f; import time; fri=time.struct_time((2026,12,11,21,30,0,4,345,0)); sun=time.struct_time((2026,12,13,21,30,0,6,347,0)); print('friday', f.in_session('pb2701', fri)); print('sunday', f.in_session('pb2701', sun))"

$task = Get-ScheduledTask -TaskName "MomQuantService" -ErrorAction SilentlyContinue
if ($task) {
    Stop-ScheduledTask -TaskName "MomQuantService" -ErrorAction SilentlyContinue
}
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'quant_service.py' } | ForEach-Object {
    Write-Output ("stop quant " + $_.ProcessId)
    Stop-Process -Id $_.ProcessId -Force
}
Start-Sleep -Seconds 2
if ($task) {
    Start-ScheduledTask -TaskName "MomQuantService"
    Start-Sleep -Seconds 2
    Write-Output ("quant task " + (Get-ScheduledTask -TaskName "MomQuantService").State)
}
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'quant_service.py|follow_rx000.py|close_pb_night.py' } | ForEach-Object {
    Write-Output ($_.ProcessId.ToString() + " " + $_.CommandLine)
}
