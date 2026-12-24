$ErrorActionPreference = 'Stop'
try {
    [Console]::InputEncoding = [System.Text.Encoding]::UTF8
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

function Read-ConfigFile([string]$path) {
    $map = @{}
    if (-not (Test-Path -LiteralPath $path)) { return $map }
    $utf8 = New-Object System.Text.UTF8Encoding $false
    foreach ($raw in [System.IO.File]::ReadAllLines($path, $utf8)) {
        $line = $raw.Trim().TrimStart([char]0xFEFF)
        if (-not $line -or $line.StartsWith('#') -or $line.StartsWith(';')) { continue }
        $parts = $line.Split('=', 2)
        if ($parts.Count -eq 2) {
            $map[$parts[0].Trim()] = $parts[1].Trim()
        }
    }
    return $map
}

function Test-TcpPort([string]$hostName, [int]$port, [int]$timeoutMs) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect($hostName, $port, $null, $null)
        if (-not $async.AsyncWaitHandle.WaitOne($timeoutMs, $false)) {
            return $false
        }
        $client.EndConnect($async)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function New-RdpContent([string]$address, [string]$userName) {
    return @"
screen mode id:i:2
use multimon:i:0
desktopwidth:i:1920
desktopheight:i:1080
session bpp:i:32
winposstr:s:0,1,40,40,1600,900
compression:i:1
keyboardhook:i:2
audiocapturemode:i:0
videoplaybackmode:i:1
connection type:i:7
networkautodetect:i:1
bandwidthautodetect:i:1
displayconnectionbar:i:1
enableworkspacereconnect:i:0
disable wallpaper:i:0
allow font smoothing:i:1
allow desktop composition:i:1
disable full window drag:i:0
disable menu anims:i:0
disable themes:i:0
disable cursor setting:i:0
bitmapcachepersistenable:i:1
full address:s:$address
audiomode:i:2
redirectprinters:i:0
redirectcomports:i:0
redirectsmartcards:i:0
redirectclipboard:i:1
redirectposdevices:i:0
autoreconnection enabled:i:1
authentication level:i:2
prompt for credentials:i:0
negotiate security layer:i:1
gatewayhostname:s:
gatewayusagemethod:i:4
gatewaycredentialssource:i:4
gatewayprofileusagemethod:i:0
promptcredentialonce:i:1
use redirection server name:i:0
rdgiskdcproxy:i:0
kdcproxyname:s:
username:s:$userName
"@
}

function Read-RequiredAddress {
    while ($true) {
        $value = Read-Host '请输入这台电脑要连接的服务器公网地址'
        if ($null -eq $value) { continue }
        $value = $value.Trim()
        if ($value) { return $value }
        Write-Host '服务器地址不能为空，请重新输入。' -ForegroundColor Yellow
    }
}

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$configPath = Join-Path $scriptDir '连接配置.txt'
$config = Read-ConfigFile $configPath

Write-Host ''
Write-Host '========================================'
Write-Host '  本地一键配置远程桌面'
Write-Host '========================================'
Write-Host ''

$server = [string]$config['服务器地址']
$displayName = [string]$config['桌面名称']
$userName = [string]$config['用户名']
$portText = [string]$config['端口']

if (-not $server) {
    Write-Host '没有找到连接配置文件，必须手动输入服务器地址。'
    Write-Host '请只填写你自己那台服务器的公网地址，不要填写别人的服务器。'
    Write-Host ''
    $server = Read-RequiredAddress
} else {
    Write-Host '已从连接配置.txt 读到服务器地址。'
    Write-Host '请确认这是你自己的服务器，不是别人的。'
    Write-Host ''
}

if (-not $displayName) {
    $typedName = Read-Host '桌面上显示的名称（直接回车则使用 服务器远程桌面）'
    if ($typedName) { $displayName = $typedName } else { $displayName = '服务器远程桌面' }
}
if (-not $userName) { $userName = 'Administrator' }
if (-not $portText) { $portText = '3389' }

$server = $server.Trim()
$displayName = ($displayName.Trim() -replace '[\\/:*?"<>|]', '')
$userName = $userName.Trim()
$port = 3389
if (-not [int]::TryParse($portText, [ref]$port)) {
    throw '端口必须是数字，例如 3389。'
}
if (-not $server) { throw '服务器地址不能为空。' }
if (-not $displayName) { $displayName = '服务器远程桌面' }

$fullAddress = $server
if ($port -ne 3389) { $fullAddress = ($server + ':' + $port) }

$mstsc = Join-Path $env:SystemRoot 'System32\mstsc.exe'
if (-not (Test-Path -LiteralPath $mstsc)) {
    throw '这台电脑没有远程桌面程序 mstsc.exe，无法配置。'
}

Write-Host ('正在检查服务器 ' + $fullAddress + ' ...')
$portOpen = Test-TcpPort $server $port 4000

Write-Host ''
Write-Host '========================================'
Write-Host '  请确认将要连接的服务器'
Write-Host '========================================'
Write-Host ('服务器地址: ' + $fullAddress)
Write-Host ('用户名: ' + $userName)
Write-Host ('桌面图标名称: ' + $displayName + '.rdp')
if ($portOpen) {
    Write-Host '端口检查: 可以连通'
} else {
    Write-Host '端口检查: 目前连不通' -ForegroundColor Yellow
}
Write-Host ''
Write-Host '如果上面的地址不是你自己的服务器，请不要继续。'
$confirm = Read-Host '确认无误请输入 Y，然后按回车；输入其他内容则取消'
if ($confirm -notin @('Y', 'y', '是')) {
    Write-Host ''
    Write-Host '已取消，没有在桌面生成远程桌面图标。' -ForegroundColor Yellow
    Write-Host ''
    exit 0
}

$desktop = [Environment]::GetFolderPath('Desktop')
$rdpPath = Join-Path $desktop ($displayName + '.rdp')
$rdp = New-RdpContent $fullAddress $userName
$utf8Bom = New-Object System.Text.UTF8Encoding $true
[System.IO.File]::WriteAllText($rdpPath, $rdp.Replace("`n", "`r`n"), $utf8Bom)

Write-Host ''
Write-Host '配置完成。' -ForegroundColor Green
Write-Host ('已放到桌面: ' + $rdpPath)
Write-Host ('服务器: ' + $fullAddress)
Write-Host ('用户名: ' + $userName)
Write-Host ''
if ($portOpen) {
    Write-Host '服务器远程桌面端口可以连通。请双击桌面上的这个图标开始连接。' -ForegroundColor Green
} else {
    Write-Host '桌面图标已经生成，但现在还连不上服务器的远程桌面端口。' -ForegroundColor Yellow
    Write-Host '请确认:'
    Write-Host '1. 服务器上已经运行过“服务器一键配置远程桌面”'
    Write-Host '2. 阿里云安全组已放行 TCP 3389'
    Write-Host '3. 填写的公网地址是对的'
}
Write-Host ''
Write-Host '第一次连接时如果询问密码，请输入服务器的 Windows 密码，不要输入这台电脑自己的开机密码。'
Write-Host '如果出现证书提示，选择继续或是即可。'
Write-Host ''
