# ASCII: print tonight signal clocks and legs, no secrets.
import json

path = r"C:\mom_trading\runtime\state.json"
data = json.load(open(path, encoding="utf-8"))
print("keys", sorted(data.keys()) if isinstance(data, dict) else type(data).__name__)
runs = data.get("runs") if isinstance(data, dict) else None
if isinstance(runs, dict):
    items = list(runs.items())
elif isinstance(runs, list):
    items = [(str(i), run) for i, run in enumerate(runs)]
else:
    items = []
    print("runs_type", type(runs).__name__)
for key, run in items[-8:]:
    if not isinstance(run, dict):
        print(key, type(run).__name__)
        continue
    signal = run.get("signal") or {}
    long_leg = signal.get("long") or {}
    short_leg = signal.get("short") or {}
    print(
        key,
        run.get("account"),
        run.get("status"),
        signal.get("trade_date"),
        signal.get("open_at"),
        signal.get("close_at"),
        long_leg.get("instrument"),
        long_leg.get("lots"),
        short_leg.get("instrument"),
        short_leg.get("lots"),
    )
