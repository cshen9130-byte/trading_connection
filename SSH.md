# Connect to the trading server over SSH

The trading server is an Alibaba Cloud Windows ECS in Shanghai. This PC already has a key and an SSH host alias, so a normal login is one command.

## Connect

From PowerShell or Command Prompt on this PC:

```powershell
ssh trading-ecs
```

That alias is defined in `C:\Users\Administrator\.ssh\config` and expands to:

| Setting | Value |
| --- | --- |
| Host alias | `trading-ecs` |
| Public IP | `47.102.251.152` |
| Port | `22` |
| User | `Administrator` |
| Private key | `C:\Users\Administrator\.ssh\aliyun_ecs_trading` |
| Instance name | `launch-advisor-20261209` |
| Hostname on the server | `iZu599vtldpfiiZ` |
| OS | Windows Server 2022 |

The same login without the alias:

```powershell
ssh -i "$env:USERPROFILE\.ssh\aliyun_ecs_trading" Administrator@47.102.251.152
```

A login that works prints a Windows prompt for `izu599vtldpfiiz\administrator`. Leave the session with `exit`.

Run one command and disconnect:

```powershell
ssh trading-ecs "hostname"
```

Copy a file to the server:

```powershell
scp .\query_balance.py trading-ecs:C:/Users/Administrator/
```

Copy a file back:

```powershell
scp trading-ecs:C:/Users/Administrator/query_balance.py .
```

## What is already on the server

OpenSSH Server is installed and set to start automatically. The security group allows inbound TCP 22. The matching public key is in:

`C:\ProgramData\ssh\administrators_authorized_keys`

Only Administrators and SYSTEM can read that file. Windows requires those permissions for an Administrator key login. Do not open the file to Everyone.

The private key stays on this PC. Do not commit `aliyun_ecs_trading` or paste it into the repo.

## Set up the same login on another PC

1. Install the Windows OpenSSH client (Settings → Apps → Optional features → OpenSSH Client), or use the `ssh` that ships with current Windows.
2. Copy `aliyun_ecs_trading` from this PC into the other PC’s `C:\Users\<you>\.ssh\` folder. Keep it private.
3. Add this block to `C:\Users\<you>\.ssh\config`:

```
Host trading-ecs
    HostName 47.102.251.152
    User Administrator
    IdentityFile ~/.ssh/aliyun_ecs_trading
```

4. Connect with `ssh trading-ecs`. The first time, accept the host key when SSH prints the fingerprint prompt.

To authorize a new key instead of copying this one, append that key’s `.pub` line to `C:\ProgramData\ssh\administrators_authorized_keys` on the server, then lock the ACL again:

```powershell
icacls C:\ProgramData\ssh\administrators_authorized_keys /inheritance:r
icacls C:\ProgramData\ssh\administrators_authorized_keys /grant:r "*S-1-5-32-544:F"
icacls C:\ProgramData\ssh\administrators_authorized_keys /grant:r "*S-1-5-18:F"
```

`S-1-5-32-544` is the Administrators group. `S-1-5-18` is SYSTEM.

## If the connection fails

| What you see | What to check |
| --- | --- |
| `Connection timed out` or `Connection refused` | In the ECS console, confirm the instance is Running and the public IP is still `47.102.251.152`. Confirm the security group allows TCP 22. On the server, `Get-Service sshd` should be Running. |
| `Permission denied (publickey)` | The command must use `aliyun_ecs_trading`, and that public key must still be in `administrators_authorized_keys` with the ACL above. |
| Host key warning after a rebuild | The server was reinstalled. Remove the old line for `47.102.251.152` from `C:\Users\Administrator\.ssh\known_hosts`, then connect again and accept the new fingerprint. |

If SSH itself is down and you cannot log in, use Alibaba Cloud console → this instance → 远程连接, or Cloud Assistant (云助手), and start the service:

```powershell
Start-Service sshd
Set-Service sshd -StartupType Automatic
```
