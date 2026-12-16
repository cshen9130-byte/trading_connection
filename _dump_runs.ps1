$payload = Invoke-RestMethod http://127.0.0.1:8771/api/runs
$runs = $payload.runs
foreach ($run in $runs) {
    Write-Output ("RUN id={0} account={1} status={2} open={3} close={4}" -f $run.id, $run.account, $run.status, $run.open_state, $run.close_state)
    Write-Output ("  scale={0} updated={1}" -f $run.signal_scale, $run.updated)
    Write-Output ("  text={0}" -f $run.text)
    Write-Output ("  message={0}" -f $run.message)
    if ($run.signal) {
        $s = $run.signal
        Write-Output ("  signal open_at={0} close_at={1}" -f $s.open_at, $s.close_at)
        if ($s.long) { Write-Output ("  long {0} {1}" -f $s.long.lots, $s.long.instrument) }
        if ($s.short) { Write-Output ("  short {0} {1}" -f $s.short.lots, $s.short.instrument) }
    }
    Write-Output "  log:"
    foreach ($line in $run.log) { Write-Output ("    {0}" -f $line) }
    Write-Output ""
}
Write-Output "===== service.log tail ====="
Get-Content C:\mom_trading\runtime\service.log -Tail 30
Write-Output "===== follow ====="
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | ForEach-Object {
    if ($_.CommandLine -match "quant_service|follow_rx") {
        Write-Output ("pid={0} {1}" -f $_.ProcessId, $_.CommandLine)
    }
}
$links = "C:\mom_trading\runtime\follow_links.json"
if (Test-Path $links) {
    Write-Output "links:"
    Get-Content $links -Raw
}
foreach ($name in @("follow_rx388_state.json","follow_rx391_state.json","follow_rx313_state.json")) {
    $path = Join-Path "C:\mom_trading\runtime" $name
    if (-not (Test-Path $path)) { continue }
    Write-Output "----- $name -----"
    $raw = Get-Content $path -Raw -Encoding UTF8
    if ($raw.Length -gt 1500) { $raw = $raw.Substring(0,1500) }
    Write-Output $raw
}
