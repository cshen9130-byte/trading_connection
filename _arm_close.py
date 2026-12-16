# -*- coding: utf-8 -*-
"""Keep tomorrow's close for the zinc/copper pair opened by hand."""
import json
from datetime import datetime
from pathlib import Path

path = Path(r"C:\mom_trading\runtime\state.json")
data = json.loads(path.read_text(encoding="utf-8"))
runs = [run for run in data.get("runs") or [] if run.get("id") == "rx000-follow"]
if len(runs) != 1:
    raise SystemExit("rx000-follow missing")
run = runs[0]
signal = run.get("signal") or {}
long_leg = signal.get("long") or {}
short_leg = signal.get("short") or {}
if signal.get("close_at") != "2026-12-16 14:55:00":
    raise SystemExit("close time changed: %s" % signal.get("close_at"))
if long_leg.get("instrument") != "zn2701" or int(long_leg.get("lots") or 0) != 36:
    raise SystemExit("long leg is not 36 zn2701")
if short_leg.get("instrument") != "cu2701" or int(short_leg.get("lots") or 0) != 8:
    raise SystemExit("short leg is not 8 cu2701")
if run.get("open_state") != "sent" or run.get("close_state") != "pending":
    raise SystemExit("open=%s close=%s" % (run.get("open_state"), run.get("close_state")))
stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
text = "手动开出的锌多铜空仍按信号平，2026-12-16 14:55:00 平今"
run["status"] = "running"
run["worker"] = None
run["message"] = text
run["updated"] = stamp
log = run.get("log") if isinstance(run.get("log"), list) else []
log.append("%s %s" % (stamp, text))
run["log"] = log
path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print("armed", run["status"], run["open_state"], run["close_state"], signal["close_at"])
