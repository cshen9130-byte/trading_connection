from openctp_ctp import thosttraderapi as td
print("five", td.THOST_FTDC_OPT_FiveLevelPrice)
print("ioc", td.THOST_FTDC_TC_IOC)
import signal_rules as rules
from datetime import datetime
close_at = datetime(2026, 12, 22, 14, 55, 0)
print("retry_until", rules.close_retry_until(close_at))
print("allowed_1457", rules.initial_close_allowed(datetime(2026, 12, 22, 14, 57, 0), close_at))
