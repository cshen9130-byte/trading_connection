# ASCII: confirm the deployed day-signal close is market IOC until 15:00.
from pathlib import Path

text = Path(r"C:\mom_trading\signal_execute.py").read_text(encoding="utf-8")
rules = Path(r"C:\mom_trading\signal_rules.py").read_text(encoding="utf-8")
checks = [
    ("market close", "def send_close_ioc" in text and "THOST_FTDC_OPT_AnyPrice" in text),
    ("five-level fallback", "THOST_FTDC_OPT_FiveLevelPrice" in text),
    ("retry until close window end", "close_retry_until" in text),
    ("close window is 5 minutes", "CLOSE_LATE = timedelta(minutes=5)" in rules),
    ("60 lot split", "MARKET_MAX_LOTS = 60" in text),
    ("close today and yesterday split", "THOST_FTDC_OF_CloseToday" in text and "THOST_FTDC_OF_CloseYesterday" in text),
]
ok = True
for name, passed in checks:
    print(("OK" if passed else "MISSING"), name)
    ok = ok and passed
raise SystemExit(0 if ok else 1)
