# ASCII: print live signal runs and scales. No secrets.
import json
import urllib.request
from pathlib import Path

raw = Path(r"C:\mom_trading\_peek_tonight.py").read_bytes()[:8]
print("self_bytes", list(raw))
health = json.loads(urllib.request.urlopen("http://127.0.0.1:8771/api/health", timeout=5).read().decode("utf-8"))
print("health", health.get("ok"), health.get("now"))
body = json.loads(urllib.request.urlopen("http://127.0.0.1:8771/api/runs", timeout=8).read().decode("utf-8"))
for run in body.get("runs") or []:
    if run.get("account") not in ("rx000", "rc20"):
        continue
    signal = run.get("signal") or {}
    long_leg = signal.get("long") or {}
    short_leg = signal.get("short") or {}
    print(
        run.get("id"),
        run.get("account"),
        "status", run.get("status"),
        "open", run.get("open_state"),
        "close", run.get("close_state"),
        "scale", run.get("signal_scale"),
        "date", signal.get("trade_date"),
        "open_at", signal.get("open_at"),
        "close_at", signal.get("close_at"),
        "long", long_leg.get("display"), long_leg.get("lots"),
        "short", short_leg.get("display"), short_leg.get("lots"),
        "msg", (run.get("message") or "")[:180],
    )

state = json.loads(Path(r"C:\mom_trading\runtime\state.json").read_text(encoding="utf-8"))
runs = state.get("runs") if isinstance(state, dict) else state
if isinstance(runs, list):
    for run in runs:
        if run.get("account") in ("rx000", "rc20"):
            print("state_scale", run.get("account"), run.get("signal_scale"), "status", run.get("status"))
