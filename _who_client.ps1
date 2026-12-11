$procs = Get-CimInstance Win32_Process -Filter "Name = 'RohonServerRiskControl.exe'"
foreach ($p in $procs) {
    $owner = Invoke-CimMethod -InputObject $p -MethodName GetOwner
    '{0} session={1} user={2}\{3}' -f $p.ProcessId, $p.SessionId, $owner.Domain, $owner.User
    $p.CommandLine
}
whoami
