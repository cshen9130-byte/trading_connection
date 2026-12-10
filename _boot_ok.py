import os
import subprocess
import sys

login = r"C:\mom_trading\RH_risk_client_info.txt"
print("login_file", os.path.isfile(login), os.path.getsize(login) if os.path.isfile(login) else 0)
proc = subprocess.run([sys.executable, "-u", r"C:\mom_trading\boot_follow.py"], capture_output=True, text=True)
print(proc.stdout.strip())
print("boot_exit", proc.returncode)
