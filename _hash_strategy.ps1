$names = @('follow_rx000.py','quant_service.py','signal_execute.py','signal_rules.py','mirror_lots.py','boot_follow.py','start_follow.py')
foreach ($name in $names) {
    $path = Join-Path 'C:\mom_trading' $name
    if (Test-Path $path) {
        $hash = (Get-FileHash $path -Algorithm SHA256).Hash.Substring(0,12)
        Write-Output ($hash + ' ' + $name)
    }
}
Write-Output '---- runtime ----'
Get-ChildItem C:\mom_trading\runtime -File | Sort-Object LastWriteTime -Descending | ForEach-Object {
    Write-Output ($_.LastWriteTime.ToString('yyyy-MM-dd HH:mm') + ' ' + $_.Length + ' ' + $_.Name)
}
