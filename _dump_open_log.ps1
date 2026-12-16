$root = "C:\mom_trading\runtime"
Get-ChildItem $root -File | Select-Object Name, Length, LastWriteTime | Format-Table -AutoSize | Out-String -Width 200
$names = @("rx000-follow-open.log", "service.log")
foreach ($name in $names) {
    $path = Join-Path $root $name
    if (-not (Test-Path $path)) { continue }
    Write-Output "===== $name ====="
    Select-String -Path $path -Pattern "zn2701|23025|21:00" | Select-Object -Last 40 | ForEach-Object { $_.Line }
}
