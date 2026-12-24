$ErrorActionPreference = 'Stop'
try {
    [Console]::InputEncoding = [System.Text.Encoding]::UTF8
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($id)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not (Test-Admin)) {
    $self = $MyInvocation.MyCommand.Path
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList @(
        '-NoProfile',
        '-ExecutionPolicy', 'Bypass',
        '-File', "`"$self`""
    ) | Out-Null
    exit 0
}

function Write-Step([string]$text) {
    Write-Host $text
}

function Get-AliyunMeta([string]$path) {
    try {
        return (Invoke-RestMethod -Uri ("http://100.100.100.200/latest/meta-data/" + $path) -TimeoutSec 3)
    } catch {
        return $null
    }
}

Write-Host ''
Write-Host '========================================'
Write-Host '  服务器一键配置远程桌面'
Write-Host '========================================'
Write-Host ''

Write-Step '1/5 正在打开远程桌面...'
Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server' -Name 'fDenyTSConnections' -Value 0
Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp' -Name 'UserAuthentication' -Value 1

Write-Step '2/5 正在启动远程桌面服务...'
Set-Service -Name TermService -StartupType Automatic
Start-Service -Name TermService

Write-Step '3/5 正在放行本机防火墙...'
$groups = @('Remote Desktop', '远程桌面')
foreach ($group in $groups) {
    try { Enable-NetFirewallRule -DisplayGroup $group -ErrorAction Stop } catch {}
    try { netsh advfirewall firewall set rule group="$group" new enable=Yes | Out-Null } catch {}
}
$ruleName = 'MomTrading-RDP-3389'
if (-not (Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name $ruleName -DisplayName '远程桌面 3389' -Direction Inbound -Protocol TCP -LocalPort 3389 -Action Allow | Out-Null
} else {
    Enable-NetFirewallRule -Name $ruleName | Out-Null
}

Write-Step '4/5 正在确认 3389 端口...'
$listening = $false
for ($i = 0; $i -lt 10; $i++) {
    $listen = Get-NetTCPConnection -LocalPort 3389 -State Listen -ErrorAction SilentlyContinue
    if ($listen) { $listening = $true; break }
    Start-Sleep -Seconds 1
}

Write-Step '5/5 正在整理连接信息...'
$hostname = $env:COMPUTERNAME
$publicIp = Get-AliyunMeta 'eipv4'
if (-not $publicIp) { $publicIp = Get-AliyunMeta 'public-ipv4' }
$privateIp = Get-AliyunMeta 'private-ipv4'
if (-not $privateIp) {
    $privateIp = (
        Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike '127.*' -and $_.PrefixOrigin -ne 'WellKnown' } |
        Select-Object -ExpandProperty IPAddress -First 1
    )
}

$desktop = [Environment]::GetFolderPath('Desktop')
$resultPath = Join-Path $desktop '远程桌面配置结果.txt'
$publicText = $(if ($publicIp) { [string]$publicIp } else { '未自动检测到，请到阿里云控制台查看' })
$privateText = $(if ($privateIp) { [string]$privateIp } else { '未知' })
$listenText = $(if ($listening) { '正常' } else { '未检测到，请重试或检查服务' })
$lines = @(
    '远程桌面配置结果',
    ('时间: ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')),
    ('计算机名: ' + $hostname),
    ('公网地址: ' + $publicText),
    ('内网地址: ' + $privateText),
    '端口: 3389',
    '用户名: Administrator',
    ('3389 监听: ' + $listenText),
    '',
    '下一步:',
    '1. 确认阿里云安全组已放行 TCP 3389',
    '2. 把公网地址发给要连接的人',
    '3. 在对方电脑上运行“本地一键配置远程桌面”'
)
$utf8Bom = New-Object System.Text.UTF8Encoding $true
[System.IO.File]::WriteAllLines($resultPath, $lines, $utf8Bom)

Write-Host ''
if ($listening) {
    Write-Host '配置完成。这台服务器已经可以接受远程桌面连接。' -ForegroundColor Green
} else {
    Write-Host '配置已执行，但还没有检测到 3389 在监听。请把下面的结果发给技术人员。' -ForegroundColor Yellow
}
Write-Host ''
Write-Host ('计算机名: ' + $hostname)
Write-Host ('公网地址: ' + $publicText)
Write-Host ('内网地址: ' + $privateText)
Write-Host '端口: 3389'
Write-Host '用户名: Administrator'
Write-Host ''
Write-Host '请注意:'
Write-Host '- 密码不会显示，也不会被这个程序修改。'
Write-Host '- 如果本地仍然连不上，请在阿里云控制台确认安全组已放行 TCP 3389。'
Write-Host ('- 结果已保存到桌面: ' + $resultPath)
Write-Host ''
Write-Host '可以把公网地址发给需要连接的人，然后在对方电脑上运行“本地一键配置远程桌面”。'
Write-Host ''
