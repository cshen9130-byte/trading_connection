Get-ChildItem C:\mom_trading -File | Where-Object { $_.Extension -in '.py','.ps1','.json','.txt','.md' } | Sort-Object LastWriteTime -Descending | ForEach-Object {
    Write-Output ($_.LastWriteTime.ToString("yyyy-MM-dd HH:mm") + " " + $_.Length + " " + $_.Name)
}
