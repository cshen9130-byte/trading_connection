# ASCII: confirm tonight open and leftover SN close start together.
from pathlib import Path

text = Path(r"C:\mom_trading\signal_execute.py").read_text(encoding="utf-8")
checks = [
    ("SN close helper", "def _close_leftover_sn" in text),
    ("SN close starts in parallel", "def _start_leftover_sn" in text),
    ("open waits for SN thread after", "def _finish_leftover_sn" in text),
    ("session serializes CTP requests", "self.api_lock = threading.RLock()" in text),
    ("session serializes position queries", "self.query_lock = threading.Lock()" in text),
    ("no SN-then-open leftover wait", "LEFTOVER_SN_OPEN_UNTIL" not in text),
    ("rx000 cap 8", '"rx000": 8' in text),
    ("rc20 cap 6", '"rc20": 6' in text),
    ("market split 60", "MARKET_MAX_LOTS = 60" in text),
]
ok = True
for name, passed in checks:
    print(("OK" if passed else "MISSING"), name)
    ok = ok and passed
raise SystemExit(0 if ok else 1)
