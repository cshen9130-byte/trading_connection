# ASCII: confirm deployed open worker has leftover SN close and 60-lot split.
from pathlib import Path

text = Path(r"C:\mom_trading\signal_execute.py").read_text(encoding="utf-8")
needles = [
    "MARKET_MAX_LOTS = 60",
    "LEFTOVER_SN_DATE = \"2026-12-23\"",
    "LEFTOVER_SN_CAP = {\"rx000\": 8, \"rc20\": 6}",
    "def _close_leftover_sn",
    "def _close_chunks",
]
for item in needles:
    print(("OK" if item in text else "MISSING"), item)
