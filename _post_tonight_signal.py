# ASCII: submit tonight's day signal to rx000 and rc20. No secrets.
import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8771"
TEXT = (
    "\u4ea4\u6613\u65e5\u671f\uff1a 2026-12-23 "
    "\u591a\u5934\uff1a 8.0 \u624b ZN2702 "
    "\u7a7a\u5934\uff1a 13.0 \u624b PB2702"
)
RUNS = ("rx000-follow", "rc20-follow")


def call(method, path, body=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        BASE + path,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            parsed = {"ok": False, "error": payload}
        return exc.code, parsed


def show(run):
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
        "msg", (run.get("message") or "").encode("unicode_escape").decode(),
    )


def main():
    for run_id in RUNS:
        code, payload = call("POST", "/api/runs/%s/signal" % run_id, {"text": TEXT})
        print("post", run_id, code, "ok", payload.get("ok"), "error", payload.get("error"))
        run = payload.get("run") or {}
        if run:
            show(run)
    code, payload = call("GET", "/api/runs")
    print("list", code)
    for run in payload.get("runs") or []:
        if run.get("account") in ("rx000", "rc20"):
            show(run)


if __name__ == "__main__":
    main()
