# Start the order service if its scheduled task is not already running.
# A second quant_service sees the port in use and exits.
$task = Get-ScheduledTask -TaskName "MomQuantService" -ErrorAction SilentlyContinue
if (-not $task) {
    exit 1
}
if ($task.State -ne "Running") {
    Start-ScheduledTask -TaskName "MomQuantService"
}
exit 0
