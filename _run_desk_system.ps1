$cmd = @'
@echo off
"C:\Program Files\Python312\python.exe" C:\mom_trading\desktops.py > C:\mom_trading\desk_out.txt 2>&1
'@
Set-Content -Path C:\mom_trading\run_desk.cmd -Value $cmd -Encoding ASCII
if (Test-Path C:\mom_trading\desk_out.txt) { Remove-Item C:\mom_trading\desk_out.txt -Force }
schtasks /Create /TN MomRx388Desk /TR "C:\mom_trading\run_desk.cmd" /SC ONCE /ST 23:59 /RU SYSTEM /RL HIGHEST /F
schtasks /Run /TN MomRx388Desk
$deadline = (Get-Date).AddSeconds(30)
do {
    Start-Sleep -Seconds 1
} while ((Get-Date) -lt $deadline -and -not (Test-Path C:\mom_trading\desk_out.txt))
Start-Sleep -Seconds 2
if (Test-Path C:\mom_trading\desk_out.txt) { Get-Content C:\mom_trading\desk_out.txt -Raw } else { "NO_OUTPUT" }
schtasks /Delete /TN MomRx388Desk /F
