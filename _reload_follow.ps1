Write-Output "---- opened before ----"
Get-Content C:\mom_trading\follow_opened.json -Encoding UTF8
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*follow_rx000.py*' } | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force
    Write-Output ("stopped " + $_.ProcessId)
}
Start-Sleep -Seconds 2
& "C:\Program Files\Python312\python.exe" C:\mom_trading\runtime\arm_follow.py
Start-Sleep -Seconds 18
Write-Output "---- procs ----"
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*follow_rx000.py*' } | ForEach-Object {
    Write-Output ("PID " + $_.ProcessId)
}
Write-Output "---- opened after ----"
Get-Content C:\mom_trading\follow_opened.json -Encoding UTF8
Write-Output "---- log ----"
Get-Content C:\mom_trading\follow_rx000.log -Tail 12 -Encoding UTF8
