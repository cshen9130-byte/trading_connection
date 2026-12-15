# Install local Postgres and copy strategy logs into it.
# The trading processes do not run this file. Task Scheduler runs it at 06:30,
# after the night session and before the day session. A clock check exits
# before any download or database work when a session is within 90 minutes.
param([switch]$Register)

$ErrorActionPreference = "Stop"
$Root = "C:\mom_trading"
$Runtime = Join-Path $Root "runtime"
$Log = Join-Path $Runtime "strategy_db.log"
$Secret = Join-Path $Runtime "strategy_db.secret"
$PgRoot = "C:\PostgreSQL\16"
$PgBin = Join-Path $PgRoot "bin"
$PgData = Join-Path $PgRoot "data"
$Service = "postgresql-mom"
$ZipUrl = "https://get.enterprisedb.com/postgresql/postgresql-16.16-2-windows-x64-binaries.zip"
$ShaUrl = "$ZipUrl.sha256"
$Zip = Join-Path $Runtime "pg-install\postgresql-16.16-2-windows-x64-binaries.zip"

function Write-Note([string]$text) {
    if (-not (Test-Path $Runtime)) {
        New-Item -ItemType Directory -Path $Runtime | Out-Null
    }
    $line = "{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $text
    Add-Content -Path $Log -Value $line -Encoding utf8
}

function Test-SessionSoon {
    $now = Get-Date
    foreach ($shift in @(0, 90)) {
        $at = $now.AddMinutes($shift)
        $minute = $at.Hour * 60 + $at.Minute
        $busy = ($minute -ge (8 * 60 + 50) -and $minute -le (11 * 60 + 35)) -or
            ($minute -ge (13 * 60 + 20) -and $minute -le (15 * 60 + 10)) -or
            ($minute -ge (20 * 60 + 50)) -or
            ($minute -le (2 * 60 + 40))
        if ($busy) { return $true }
    }
    return $false
}

function New-Token {
    $alphabet = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789".ToCharArray()
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $chars = foreach ($b in $bytes) { $alphabet[$b % $alphabet.Length] }
    return -join $chars
}

function Protect-Secret([string]$path) {
    & icacls $path /inheritance:r | Out-Null
    & icacls $path /grant:r "*S-1-5-32-544:F" | Out-Null
    & icacls $path /grant:r "*S-1-5-18:F" | Out-Null
}

function Ensure-Secret {
    if (Test-Path $Secret) { return }
    $body = @(
        ("admin_password={0}" -f (New-Token))
        ("app_password={0}" -f (New-Token))
        "port=5432"
    ) -join "`r`n"
    Set-Content -Path $Secret -Value $body -Encoding ascii
    Protect-Secret $Secret
}

function Read-SecretValue([string]$key) {
    foreach ($line in Get-Content -Path $Secret) {
        if ($line.StartsWith("$key=")) { return $line.Substring($key.Length + 1) }
    }
    throw "secret is missing $key"
}

function Set-SecretValue([string]$key, [string]$value) {
    $lines = @()
    $found = $false
    foreach ($line in Get-Content -Path $Secret) {
        if ($line.StartsWith("$key=")) {
            $lines += "$key=$value"
            $found = $true
        } else {
            $lines += $line
        }
    }
    if (-not $found) { $lines += "$key=$value" }
    Set-Content -Path $Secret -Value ($lines -join "`r`n") -Encoding ascii
    Protect-Secret $Secret
}

function Test-PortFree([int]$port) {
    $busy = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    return -not $busy
}

function Get-ExpectedHash {
    $text = (Invoke-WebRequest -Uri $ShaUrl -UseBasicParsing).Content
    if ($text -match "([A-Fa-f0-9]{64})") { return $Matches[1].ToUpper() }
    throw "checksum file has no hash"
}

function Install-PostgresBits {
    if (Test-SessionSoon) {
        Write-Note "skip download, session is close"
        exit 0
    }
    $free = (Get-PSDrive -Name C).Free
    if ($free -lt 2GB) {
        Write-Note "not enough free disk for postgres"
        exit 1
    }
    $folder = Split-Path $Zip
    if (-not (Test-Path $folder)) {
        New-Item -ItemType Directory -Path $folder | Out-Null
    }
    $expected = Get-ExpectedHash
    $have = ""
    if (Test-Path $Zip) {
        $have = (Get-FileHash -Path $Zip -Algorithm SHA256).Hash.ToUpper()
    }
    if ($have -ne $expected) {
        Write-Note "downloading postgres"
        if (Test-Path $Zip) { Remove-Item $Zip -Force }
        try {
            Start-BitsTransfer -Source $ZipUrl -Destination $Zip -Priority Low -ErrorAction Stop
        } catch {
            Invoke-WebRequest -Uri $ZipUrl -OutFile $Zip -UseBasicParsing
        }
        $have = (Get-FileHash -Path $Zip -Algorithm SHA256).Hash.ToUpper()
        if ($have -ne $expected) {
            Write-Note "postgres checksum mismatch"
            exit 1
        }
    }
    Write-Note "postgres checksum ok"
    if (Test-SessionSoon) {
        Write-Note "skip unpack, session is close"
        exit 0
    }
    $unpack = Join-Path $folder "unpack"
    if (Test-Path $unpack) { Remove-Item $unpack -Recurse -Force }
    Expand-Archive -Path $Zip -DestinationPath $unpack -Force
    $pgsql = Join-Path $unpack "pgsql"
    if (-not (Test-Path (Join-Path $pgsql "bin\initdb.exe"))) {
        Write-Note "postgres archive has no initdb"
        exit 1
    }
    if (Test-Path $PgRoot) { Remove-Item $PgRoot -Recurse -Force }
    New-Item -ItemType Directory -Path (Split-Path $PgRoot) -ErrorAction SilentlyContinue | Out-Null
    Move-Item $pgsql $PgRoot
    Remove-Item $unpack -Recurse -Force
}

function Invoke-Initdb([string[]]$extra) {
    if (Test-Path $PgData) { Remove-Item $PgData -Recurse -Force }
    $pw = Join-Path $Runtime "pg-install\pw.txt"
    New-Item -ItemType Directory -Path (Split-Path $pw) -Force | Out-Null
    Set-Content -Path $pw -Value (Read-SecretValue "admin_password") -Encoding ascii -NoNewline
    & (Join-Path $PgBin "initdb.exe") -D $PgData -U postgres --pwfile=$pw --auth-local=scram-sha-256 --auth-host=scram-sha-256 @extra
    $code = $LASTEXITCODE
    Remove-Item $pw -Force -ErrorAction SilentlyContinue
    return $code
}

function Start-Cluster {
    if (-not (Test-Path (Join-Path $PgData "PG_VERSION"))) {
        if (Test-SessionSoon) {
            Write-Note "skip initdb, session is close"
            exit 0
        }
        $code = Invoke-Initdb @("-E", "UTF8")
        if ($code -ne 0) {
            Write-Note "initdb retry with locale C"
            $code = Invoke-Initdb @("-E", "UTF8", "--locale=C")
        }
        if ($code -ne 0) {
            Write-Note "initdb failed $code"
            exit 1
        }
        $port = 5432
        if (-not (Test-PortFree 5432)) { $port = 5433 }
        Set-SecretValue "port" "$port"
        Add-Content -Path (Join-Path $PgData "postgresql.conf") -Value ("port = {0}" -f $port)
        Add-Content -Path (Join-Path $PgData "postgresql.conf") -Value "listen_addresses = '127.0.0.1'"
    }
    $existing = Get-Service -Name $Service -ErrorAction SilentlyContinue
    if (-not $existing) {
        & (Join-Path $PgBin "pg_ctl.exe") register -N $Service -D $PgData -S auto
        & sc.exe config $Service "start= delayed-auto" | Out-Null
    }
    $svc = Get-Service -Name $Service
    if ($svc.Status -ne "Running") { Start-Service -Name $Service }
    Write-Note "postgres service running"
}

function Ensure-Postgres {
    if ((Test-Path (Join-Path $PgBin "initdb.exe")) -and (Test-Path (Join-Path $PgData "PG_VERSION"))) {
        $svc = Get-Service -Name $Service -ErrorAction SilentlyContinue
        if ($svc -and $svc.Status -ne "Running") { Start-Service -Name $Service }
        return
    }
    if (-not (Test-Path (Join-Path $PgBin "initdb.exe"))) {
        Install-PostgresBits
    }
    Start-Cluster
}

function Get-Python {
    $candidate = "C:\Program Files\Python312\python.exe"
    if (Test-Path $candidate) { return $candidate }
    $found = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    throw "python is not installed"
}

function Ensure-Venv {
    $venvPy = Join-Path $Runtime "strategy_db_venv\Scripts\python.exe"
    if (-not (Test-Path $venvPy)) {
        & (Get-Python) -m venv (Join-Path $Runtime "strategy_db_venv")
    }
    & $venvPy -c "import psycopg"
    if ($LASTEXITCODE -ne 0) {
        & $venvPy -m pip install --disable-pip-version-check --only-binary=:all: "psycopg[binary]>=3.2,<4"
    }
    return $venvPy
}

function Register-MomStrategyDb {
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File C:\mom_trading\install_strategy_db.ps1" -WorkingDirectory $Root
    $daily = New-ScheduledTaskTrigger -Daily -At 6:30am
    $onceAt = Get-Date -Hour 16 -Minute 10 -Second 0
    $triggers = @($daily)
    if ($onceAt -gt (Get-Date)) {
        $triggers += New-ScheduledTaskTrigger -Once -At $onceAt
    }
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 80) -Priority 8
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName "MomStrategyDb" -Action $action -Trigger $triggers -Settings $settings -Principal $principal -Description "Copy strategy logs into local Postgres while the market is closed. Does not send orders." -Force | Out-Null
    Write-Note "scheduled MomStrategyDb"
}

if ($Register) {
    Register-MomStrategyDb
    exit 0
}

try { (Get-Process -Id $PID).PriorityClass = "BelowNormal" } catch { }

if (Test-SessionSoon) {
    Write-Note "skip, market session or session soon"
    exit 0
}

Ensure-Secret
Ensure-Postgres
$python = Ensure-Venv
$script = Join-Path $Root "strategy_db.py"
& $python $script --bootstrap
$code = $LASTEXITCODE
if ($code -eq 10) {
    Restart-Service -Name $Service
    $ready = $false
    foreach ($try in 1..20) {
        Start-Sleep -Seconds 1
        $svc = Get-Service -Name $Service
        if ($svc.Status -eq "Running") { $ready = $true; break }
    }
    if (-not $ready) {
        Write-Note "postgres did not return after restart"
        exit 1
    }
    & $python $script --bootstrap
    $code = $LASTEXITCODE
}
if ($code -ne 0) { exit $code }
& $python $script
exit $LASTEXITCODE
