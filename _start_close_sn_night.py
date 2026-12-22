# -*- coding: utf-8 -*-
"""Do not start a second leftover SN login tonight.

The day-signal open worker on rx000 and rc20 closes leftover SN2702 on the
same login at the same time as the 21:00 ZN/PB open. A separate waiter
would kick that open off the account.
"""


def main():
    print("not starting leftover SN waiters; tonight open worker closes SN with the ZN/PB open", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
