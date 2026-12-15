# -*- coding: utf-8 -*-
"""Copy strategy logs into Postgres on this machine.

The trading processes do not import this file and do not connect to the
database. A scheduled task runs it once a day, after the night session and
before the day session. If the clock is inside a session, or a session starts
within 90 minutes, the process exits before it reads a strategy file.

Follow lines name the account being copied and that account's order id.
Signal orders are stored separately: they belong to the account that sent
them and do not follow another account.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
SECRET_NAME = "strategy_db.secret"
OUR_ACCOUNT = "rx222"
HOLD_MINUTES = 90
CHUNK = 4 * 1024 * 1024

# Minutes from midnight. Inclusive. Shanghai clock, which is this server's clock.
# Morning covers 09:00-11:30, afternoon covers 13:30-15:00 and the 14:55 close,
# night covers 21:00 through 02:30.
_BUSY = (
    (8 * 60 + 50, 11 * 60 + 35),
    (13 * 60 + 20, 15 * 60 + 10),
    (20 * 60 + 50, 24 * 60),
    (0, 2 * 60 + 40),
)

_TS = r"(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})"
_FOLLOW_HEAD = re.compile(
    _TS + r" (?P<account>[a-z][a-z0-9]{1,15}) (?P<op>open|close) (?P<rest>.*)$"
)
_FOLLOW_TAIL = re.compile(
    r" vol=(?P<qty>\d+)(?: px=(?P<price>\d+(?:\.\d+)?))? ref=(?P<ref>\S+) "
    r"ret=(?P<ret>-?\d+) source=(?P<source>\S+)\s*$"
)
_FOLLOW_FRONT = re.compile(
    r"^(?P<instrument>.*) (?P<side>buy|sell) (?P<bucket>open|close|cut)$"
)
_INSERT = re.compile(
    _TS + r" rx222 insert (?P<rest>.*) vol=(?P<qty>\d+) px=(?P<price>\d+(?:\.\d+)?) "
    r"ref=(?P<ref>\S+) ret=(?P<ret>-?\d+)\s*$"
)
_MARKET = re.compile(
    _TS + r" rx222 market (?P<rest>.*) vol=(?P<qty>\d+) ref=(?P<ref>\S+) "
    r"ret=(?P<ret>-?\d+) style=(?P<style>\S+)\s*$"
)
_STATUS = re.compile(
    _TS + r" rx222 order ref=(?P<ref>\S+) status=(?P<status>\S+) traded=(?P<traded>-?\d+)"
    r"(?: (?P<message>.*))?$"
)
_FILL = re.compile(
    _TS + r" rx222 fill ref=(?P<ref>\S+) (?P<instrument>.*) vol=(?P<vol>\d+) px=(?P<price>\S+)\s*$"
)
_REJECT = re.compile(
    _TS + r" rx222 insert (?:rejected|error) ref=(?P<ref>\S+) (?P<error>-?\d+) (?P<message>.*)$"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS sync_runs (
    id bigserial PRIMARY KEY,
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    ok boolean,
    detail text
);

CREATE TABLE IF NOT EXISTS file_offsets (
    path text PRIMARY KEY,
    byte_offset bigint NOT NULL,
    updated_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS follow_orders (
    id bigserial PRIMARY KEY,
    logged_at timestamp NOT NULL,
    our_account text NOT NULL,
    our_order_ref text NOT NULL,
    follows_account text NOT NULL DEFAULT '',
    follows_order_id text NOT NULL DEFAULT '',
    instrument text NOT NULL DEFAULT '',
    side text NOT NULL DEFAULT '',
    op text NOT NULL DEFAULT '',
    bucket text NOT NULL DEFAULT '',
    qty integer,
    price double precision,
    send_code integer,
    last_status text,
    last_traded integer,
    last_fill_price double precision,
    last_message text
);

CREATE UNIQUE INDEX IF NOT EXISTS follow_orders_identity
    ON follow_orders (logged_at, our_order_ref, follows_account, follows_order_id);

CREATE INDEX IF NOT EXISTS follow_orders_ref
    ON follow_orders (our_order_ref, logged_at DESC);

CREATE INDEX IF NOT EXISTS follow_orders_account
    ON follow_orders (follows_account, logged_at DESC);

CREATE TABLE IF NOT EXISTS source_orders (
    follows_account text NOT NULL,
    follows_order_id text NOT NULL,
    instrument text,
    side text,
    offset_flag text,
    hedge text,
    exchange text,
    status text,
    original_qty integer,
    traded_qty integer,
    order_time text,
    open_filled integer,
    open_sent integer,
    close_filled integer,
    close_sent integer,
    cut_filled integer,
    cut_sent integer,
    dead boolean,
    first_seen timestamp,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (follows_account, follows_order_id)
);

CREATE TABLE IF NOT EXISTS signal_runs (
    run_id text PRIMARY KEY,
    account text,
    strategy text,
    status text,
    open_state text,
    close_state text,
    signal jsonb,
    message text,
    updated_at text,
    synced_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS signal_orders (
    run_id text NOT NULL,
    action text NOT NULL,
    ord integer NOT NULL,
    account text,
    instrument text,
    side text,
    offset_flag text,
    lots integer,
    price double precision,
    traded integer,
    message text,
    detail text,
    ok boolean,
    sent boolean,
    synced_at timestamptz NOT NULL,
    PRIMARY KEY (run_id, action, ord)
);

CREATE TABLE IF NOT EXISTS mirror_settings (
    day date NOT NULL,
    source_account text NOT NULL,
    multiple_set integer,
    multiple_on boolean,
    ticks_set integer,
    ticks_on boolean,
    delay_set integer,
    delay_on boolean,
    paused boolean,
    sp_on boolean,
    sp_delay_set integer,
    sp_delay_on boolean,
    PRIMARY KEY (day, source_account)
);

ALTER TABLE mirror_settings ADD COLUMN IF NOT EXISTS sp_on boolean DEFAULT true;
ALTER TABLE mirror_settings ADD COLUMN IF NOT EXISTS sp_delay_set integer DEFAULT 1;
ALTER TABLE mirror_settings ADD COLUMN IF NOT EXISTS sp_delay_on boolean DEFAULT false;

CREATE OR REPLACE VIEW order_follow AS
SELECT
    logged_at,
    our_account,
    our_order_ref,
    NULLIF(follows_account, '') AS follows_account,
    NULLIF(follows_order_id, '') AS follows_order_id,
    instrument,
    side,
    op,
    bucket,
    qty,
    price,
    send_code,
    last_status,
    last_traded,
    last_fill_price,
    last_message
FROM follow_orders;
"""


def market_busy(moment: datetime) -> bool:
    minute = moment.hour * 60 + moment.minute
    for start, end in _BUSY:
        if start <= minute <= end:
            return True
    return False


def session_soon(moment: datetime, hold_minutes: int = HOLD_MINUTES) -> bool:
    """True when a run starting now could still be going as the session opens."""
    if market_busy(moment):
        return True
    return market_busy(moment + timedelta(minutes=hold_minutes))


def set_low_priority() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.kernel32.SetPriorityClass(
            ctypes.windll.kernel32.GetCurrentProcess(),
            0x00004000,
        )
    except (AttributeError, OSError):
        return


def _when(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def _number(text: str | None) -> float | None:
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_follow_line(line: str) -> dict | None:
    """A copied order. follows_account is whose book it came from."""
    head = _FOLLOW_HEAD.match(line.strip())
    if head is None:
        return None
    tail = _FOLLOW_TAIL.search(head.group("rest"))
    if tail is None:
        return None
    front = _FOLLOW_FRONT.match(head.group("rest")[: tail.start()].rstrip())
    if front is None:
        return None
    return {
        "logged_at": _when(head.group("ts")),
        "our_account": OUR_ACCOUNT,
        "our_order_ref": tail.group("ref"),
        "follows_account": head.group("account"),
        "follows_order_id": tail.group("source"),
        "instrument": front.group("instrument"),
        "side": front.group("side"),
        "op": head.group("op"),
        "bucket": front.group("bucket"),
        "qty": int(tail.group("qty")),
        "price": _number(tail.group("price")),
        "send_code": int(tail.group("ret")),
    }


def _split_order_rest(rest: str) -> tuple[str, str, str] | None:
    parts = rest.rsplit(" ", 2)
    if len(parts) != 3 or not parts[0]:
        return None
    return parts[0], parts[1], parts[2]


def parse_insert_line(line: str) -> dict | None:
    """An rx222 order whose log line does not name another account."""
    text = line.strip()
    head = _INSERT.match(text)
    kind = "insert"
    if head is None:
        head = _MARKET.match(text)
        kind = "market"
    if head is None:
        return None
    parts = _split_order_rest(head.group("rest"))
    if parts is None:
        return None
    instrument, side, offset = parts
    return {
        "logged_at": _when(head.group("ts")),
        "our_account": OUR_ACCOUNT,
        "our_order_ref": head.group("ref"),
        "follows_account": "",
        "follows_order_id": "",
        "instrument": instrument,
        "side": side,
        "op": kind,
        "bucket": offset,
        "qty": int(head.group("qty")),
        "price": _number(head.groupdict().get("price")),
        "send_code": int(head.group("ret")),
    }


def parse_report_line(line: str) -> dict | None:
    text = line.strip()
    status = _STATUS.match(text)
    if status is not None:
        return {
            "kind": "status",
            "logged_at": _when(status.group("ts")),
            "ref": status.group("ref"),
            "status": status.group("status"),
            "traded": int(status.group("traded")),
            "message": status.group("message") or "",
        }
    fill = _FILL.match(text)
    if fill is not None:
        return {
            "kind": "fill",
            "logged_at": _when(fill.group("ts")),
            "ref": fill.group("ref"),
            "instrument": fill.group("instrument"),
            "traded": int(fill.group("vol")),
            "price": _number(fill.group("price")),
        }
    rejected = _REJECT.match(text)
    if rejected is not None:
        return {
            "kind": "reject",
            "logged_at": _when(rejected.group("ts")),
            "ref": rejected.group("ref"),
            "status": "rejected",
            "message": "%s %s" % (rejected.group("error"), (rejected.group("message") or "").strip()),
        }
    return None


def classify_lines(lines: list[str]) -> tuple[list[dict], list[dict], list[dict]]:
    """Drop an insert that is the same order as a follow line a few seconds away."""
    follows = []
    inserts = []
    reports = []
    for line in lines:
        item = parse_follow_line(line)
        if item is not None:
            follows.append(item)
            continue
        item = parse_insert_line(line)
        if item is not None:
            inserts.append(item)
            continue
        item = parse_report_line(line)
        if item is not None:
            reports.append(item)
    kept = []
    for item in inserts:
        if _linked(item, follows):
            continue
        kept.append(item)
    return follows, kept, reports


def _linked(item: dict, follows: list[dict]) -> bool:
    for other in follows:
        if other["our_order_ref"] != item["our_order_ref"]:
            continue
        gap = abs((other["logged_at"] - item["logged_at"]).total_seconds())
        if gap <= 10:
            return True
    return False


def complete_lines(blob: bytes) -> tuple[list[str], int]:
    """Lines that end in a newline, and how many bytes those lines used."""
    cut = blob.rfind(b"\n")
    if cut < 0:
        return [], 0
    done = blob[: cut + 1]
    text = done.decode("utf-8", "replace")
    return text.splitlines(), len(done)


def _note(text: str) -> None:
    folder = HERE / "runtime"
    folder.mkdir(parents=True, exist_ok=True)
    line = "%s %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), text)
    with (folder / "strategy_db.log").open("a", encoding="utf-8") as handle:
        handle.write(line)


def _secret() -> dict[str, str]:
    path = HERE / "runtime" / SECRET_NAME
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip()
    return data


def _connect(user_key: str, dbname: str, autocommit: bool = True):
    import psycopg

    secret = _secret()
    conn = psycopg.connect(
        host="127.0.0.1",
        port=int(secret.get("port") or 5432),
        dbname=dbname,
        user="postgres" if user_key == "admin_password" else "mom_strategy",
        password=secret[user_key],
        connect_timeout=5,
    )
    conn.autocommit = autocommit
    return conn


def _apply_schema(conn) -> None:
    for statement in SCHEMA.split(";"):
        sql = statement.strip()
        if sql:
            conn.execute(sql)


def _setting(conn, name: str) -> str:
    row = conn.execute("SELECT setting FROM pg_settings WHERE name = %s", (name,)).fetchone()
    return "" if row is None else str(row[0])


def _apply_settings(conn) -> bool:
    """Return True when a restart is required for the new settings to apply."""
    restart = False
    if _setting(conn, "listen_addresses") != "127.0.0.1":
        conn.execute("ALTER SYSTEM SET listen_addresses TO '127.0.0.1'")
        restart = True
    if not _buffers_small(conn):
        conn.execute("ALTER SYSTEM SET shared_buffers TO '64MB'")
        restart = True
    if _setting(conn, "max_connections") != "20":
        conn.execute("ALTER SYSTEM SET max_connections TO '20'")
        restart = True
    conn.execute("ALTER SYSTEM SET work_mem TO '2MB'")
    conn.execute("ALTER SYSTEM SET maintenance_work_mem TO '32MB'")
    conn.execute("ALTER SYSTEM SET autovacuum_vacuum_cost_delay TO '20ms'")
    conn.execute("ALTER SYSTEM SET autovacuum_vacuum_cost_limit TO '200'")
    conn.execute("ALTER SYSTEM SET log_min_messages TO 'warning'")
    conn.execute("ALTER SYSTEM SET checkpoint_timeout TO '30min'")
    conn.execute("ALTER SYSTEM SET max_wal_size TO '256MB'")
    if not restart:
        conn.execute("SELECT pg_reload_conf()")
    return restart


def _buffers_small(conn) -> bool:
    row = conn.execute(
        "SELECT setting, COALESCE(unit, '') FROM pg_settings WHERE name = 'shared_buffers'"
    ).fetchone()
    if row is None:
        return False
    try:
        number = int(row[0])
    except (TypeError, ValueError):
        return False
    unit = str(row[1])
    if unit == "8kB":
        return number <= 8192
    return False


def _ensure_role(conn) -> None:
    secret = _secret()
    password = secret.get("app_password") or ""
    if not re.fullmatch(r"[A-Za-z0-9]+", password):
        raise SystemExit("app password missing")
    row = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = 'mom_strategy'").fetchone()
    if row is None:
        conn.execute("CREATE ROLE mom_strategy LOGIN PASSWORD '%s'" % password)
    exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = 'mom_strategy'").fetchone()
    if exists is None:
        conn.execute("CREATE DATABASE mom_strategy OWNER mom_strategy")


def bootstrap() -> int:
    admin = _connect("admin_password", "postgres")
    try:
        _ensure_role(admin)
        restart = _apply_settings(admin)
    finally:
        admin.close()
    if restart:
        _note("postgres settings changed, restart needed")
        return 10
    app = _connect("app_password", "mom_strategy")
    try:
        _apply_schema(app)
    finally:
        app.close()
    _note("schema ready")
    return 0


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError, TypeError):
        return None


def _offset(conn, path: Path) -> int:
    row = conn.execute("SELECT byte_offset FROM file_offsets WHERE path = %s", (str(path),)).fetchone()
    return 0 if row is None else int(row[0])


def _save_offset(conn, path: Path, offset: int) -> None:
    conn.execute(
        """
        INSERT INTO file_offsets (path, byte_offset, updated_at)
        VALUES (%s, %s, now())
        ON CONFLICT (path) DO UPDATE
        SET byte_offset = EXCLUDED.byte_offset, updated_at = now()
        """,
        (str(path), offset),
    )


def _read_chunk(path: Path, offset: int) -> tuple[bytes, bool]:
    size = path.stat().st_size
    if offset > size:
        offset = 0
    with path.open("rb") as handle:
        handle.seek(offset)
        blob = handle.read(CHUNK)
    return blob, offset + len(blob) >= size


def _insert_order(conn, item: dict) -> None:
    if item["follows_account"]:
        conn.execute(
            """
            DELETE FROM follow_orders
            WHERE our_order_ref = %s
              AND follows_account = ''
              AND logged_at BETWEEN %s - interval '10 seconds' AND %s + interval '10 seconds'
            """,
            (item["our_order_ref"], item["logged_at"], item["logged_at"]),
        )
    elif _has_link(conn, item):
        return
    conn.execute(
        """
        INSERT INTO follow_orders (
            logged_at, our_account, our_order_ref, follows_account, follows_order_id,
            instrument, side, op, bucket, qty, price, send_code
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (logged_at, our_order_ref, follows_account, follows_order_id) DO NOTHING
        """,
        (
            item["logged_at"],
            item["our_account"],
            item["our_order_ref"],
            item["follows_account"],
            item["follows_order_id"],
            item["instrument"],
            item["side"],
            item["op"],
            item["bucket"],
            item["qty"],
            item["price"],
            item["send_code"],
        ),
    )


def _has_link(conn, item: dict) -> bool:
    row = conn.execute(
        """
        SELECT 1 FROM follow_orders
        WHERE our_order_ref = %s
          AND follows_account <> ''
          AND logged_at BETWEEN %s - interval '10 seconds' AND %s + interval '10 seconds'
        LIMIT 1
        """,
        (item["our_order_ref"], item["logged_at"], item["logged_at"]),
    ).fetchone()
    return row is not None


def _apply_report(conn, item: dict) -> None:
    row = conn.execute(
        """
        SELECT id FROM follow_orders
        WHERE our_order_ref = %s
          AND logged_at <= %s
          AND logged_at >= %s - interval '36 hours'
        ORDER BY logged_at DESC
        LIMIT 1
        """,
        (item["ref"], item["logged_at"], item["logged_at"]),
    ).fetchone()
    if row is None:
        return
    if item["kind"] == "fill":
        conn.execute(
            """
            UPDATE follow_orders
            SET last_traded = %s, last_fill_price = %s
            WHERE id = %s
            """,
            (item["traded"], item["price"], row[0]),
        )
        return
    conn.execute(
        """
        UPDATE follow_orders
        SET last_status = %s, last_traded = COALESCE(%s, last_traded), last_message = %s
        WHERE id = %s
        """,
        (item.get("status"), item.get("traded"), item.get("message") or "", row[0]),
    )


def _ingest_file(conn, path: Path) -> int:
    if session_soon(datetime.now()):
        return 0
    offset = _offset(conn, path)
    written = 0
    while True:
        if session_soon(datetime.now()):
            _note("stop early, session is close")
            break
        size = path.stat().st_size
        if offset > size:
            offset = 0
        if offset >= size:
            break
        blob, _eof = _read_chunk(path, offset)
        if not blob:
            break
        lines, used = complete_lines(blob)
        if used <= 0:
            break
        follows, inserts, reports = classify_lines(lines)
        with conn.transaction():
            for item in follows:
                _insert_order(conn, item)
            for item in inserts:
                _insert_order(conn, item)
            for item in reports:
                _apply_report(conn, item)
            offset += used
            _save_offset(conn, path, offset)
        written += len(follows) + len(inserts)
        if offset >= size:
            break
        import time

        time.sleep(0.1)
    return written


def _follow_logs() -> list[Path]:
    named = [path for path in HERE.glob("follow_*.log") if path.name != "follow_rx000.log"]
    named.sort(key=lambda path: path.name)
    combined = HERE / "follow_rx000.log"
    if combined.exists():
        named.append(combined)
    return named


def _source_name(path: Path) -> str:
    match = re.fullmatch(r"follow_(.+)_state\.json", path.name)
    return match.group(1) if match else ""


def _when_unix(value) -> datetime | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    return datetime.fromtimestamp(number)


def _sync_sources(conn) -> int:
    folder = HERE / "runtime"
    count = 0
    if not folder.is_dir():
        return 0
    for path in sorted(folder.glob("follow_*_state.json")):
        account = _source_name(path)
        payload = _load_json(path)
        if not account or not isinstance(payload, dict):
            continue
        tracked = payload.get("tracked")
        if not isinstance(tracked, dict):
            continue
        for order_id, raw in tracked.items():
            if not isinstance(raw, dict):
                continue
            conn.execute(
                """
                INSERT INTO source_orders (
                    follows_account, follows_order_id, instrument, side, offset_flag, hedge,
                    exchange, status, original_qty, traded_qty, order_time,
                    open_filled, open_sent, close_filled, close_sent, cut_filled, cut_sent,
                    dead, first_seen, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now()
                )
                ON CONFLICT (follows_account, follows_order_id) DO UPDATE SET
                    instrument = EXCLUDED.instrument,
                    side = EXCLUDED.side,
                    offset_flag = EXCLUDED.offset_flag,
                    hedge = EXCLUDED.hedge,
                    exchange = EXCLUDED.exchange,
                    status = EXCLUDED.status,
                    original_qty = EXCLUDED.original_qty,
                    traded_qty = EXCLUDED.traded_qty,
                    order_time = EXCLUDED.order_time,
                    open_filled = EXCLUDED.open_filled,
                    open_sent = EXCLUDED.open_sent,
                    close_filled = EXCLUDED.close_filled,
                    close_sent = EXCLUDED.close_sent,
                    cut_filled = EXCLUDED.cut_filled,
                    cut_sent = EXCLUDED.cut_sent,
                    dead = EXCLUDED.dead,
                    first_seen = COALESCE(source_orders.first_seen, EXCLUDED.first_seen),
                    updated_at = now()
                """,
                (
                    account,
                    str(order_id),
                    raw.get("instrument") or "",
                    raw.get("side") or "",
                    raw.get("offset") or "",
                    raw.get("hedge") or "",
                    raw.get("exchange") or "",
                    raw.get("status") or "",
                    _int(raw.get("original")),
                    _int(raw.get("traded")),
                    raw.get("when") or "",
                    _int(raw.get("open_filled")),
                    _int(raw.get("open_sent")),
                    _int(raw.get("close_filled")),
                    _int(raw.get("close_sent")),
                    _int(raw.get("cut_filled")),
                    _int(raw.get("cut_sent")),
                    bool(raw.get("dead")),
                    _when_unix(raw.get("first_wall")),
                ),
            )
            count += 1
    return count


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _sync_signals(conn) -> int:
    state = _load_json(HERE / "runtime" / "state.json")
    runs = state.get("runs") if isinstance(state, dict) else None
    if not isinstance(runs, list):
        runs = []
    count = 0
    for run in runs:
        if not isinstance(run, dict) or not run.get("id"):
            continue
        signal = run.get("signal")
        conn.execute(
            """
            INSERT INTO signal_runs (
                run_id, account, strategy, status, open_state, close_state,
                signal, message, updated_at, synced_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, now())
            ON CONFLICT (run_id) DO UPDATE SET
                account = EXCLUDED.account,
                strategy = EXCLUDED.strategy,
                status = EXCLUDED.status,
                open_state = EXCLUDED.open_state,
                close_state = EXCLUDED.close_state,
                signal = EXCLUDED.signal,
                message = EXCLUDED.message,
                updated_at = EXCLUDED.updated_at,
                synced_at = now()
            """,
            (
                str(run.get("id")),
                run.get("account") or "",
                run.get("strategy") or "",
                run.get("status") or "",
                run.get("open_state") or "",
                run.get("close_state") or "",
                json.dumps(signal, ensure_ascii=False) if isinstance(signal, dict) else None,
                run.get("message") or "",
                run.get("updated") or "",
            ),
        )
        count += 1
        _sync_signal_results(conn, str(run.get("id")), run.get("account") or "")
    return count


def _sync_signal_results(conn, run_id: str, account: str) -> None:
    folder = HERE / "runtime"
    for action in ("open", "close"):
        payload = _load_json(folder / ("%s-%s.result.json" % (run_id, action)))
        if not isinstance(payload, dict):
            continue
        orders = payload.get("orders")
        if not isinstance(orders, list):
            orders = []
        for index, order in enumerate(orders):
            if not isinstance(order, dict):
                continue
            conn.execute(
                """
                INSERT INTO signal_orders (
                    run_id, action, ord, account, instrument, side, offset_flag,
                    lots, price, traded, message, detail, ok, sent, synced_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (run_id, action, ord) DO UPDATE SET
                    account = EXCLUDED.account,
                    instrument = EXCLUDED.instrument,
                    side = EXCLUDED.side,
                    offset_flag = EXCLUDED.offset_flag,
                    lots = EXCLUDED.lots,
                    price = EXCLUDED.price,
                    traded = EXCLUDED.traded,
                    message = EXCLUDED.message,
                    detail = EXCLUDED.detail,
                    ok = EXCLUDED.ok,
                    sent = EXCLUDED.sent,
                    synced_at = now()
                """,
                (
                    run_id,
                    action,
                    index,
                    account,
                    order.get("instrument") or "",
                    order.get("side") or "",
                    order.get("offset") or "",
                    _int(order.get("lots")),
                    _number(str(order.get("price"))) if order.get("price") not in (None, "") else None,
                    _int(order.get("traded")),
                    order.get("message") or "",
                    payload.get("detail") or "",
                    bool(payload.get("ok")),
                    bool(payload.get("sent")),
                ),
            )


def _sync_mirror(conn) -> int:
    payload = _load_json(HERE / "runtime" / "mirror.json")
    sources = payload.get("sources") if isinstance(payload, dict) else None
    if not isinstance(sources, dict):
        return 0
    day = datetime.now().date()
    count = 0
    for name, raw in sources.items():
        if not isinstance(raw, dict):
            continue
        conn.execute(
            """
            INSERT INTO mirror_settings (
                day, source_account, multiple_set, multiple_on, ticks_set, ticks_on,
                delay_set, delay_on, paused, sp_on, sp_delay_set, sp_delay_on
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (day, source_account) DO UPDATE SET
                multiple_set = EXCLUDED.multiple_set,
                multiple_on = EXCLUDED.multiple_on,
                ticks_set = EXCLUDED.ticks_set,
                ticks_on = EXCLUDED.ticks_on,
                delay_set = EXCLUDED.delay_set,
                delay_on = EXCLUDED.delay_on,
                paused = EXCLUDED.paused,
                sp_on = EXCLUDED.sp_on,
                sp_delay_set = EXCLUDED.sp_delay_set,
                sp_delay_on = EXCLUDED.sp_delay_on
            """,
            (
                day,
                str(name),
                _int(raw.get("multiple_set")),
                bool(raw.get("multiple_on")),
                _int(raw.get("ticks_set")),
                bool(raw.get("ticks_on")),
                _int(raw.get("delay_set")),
                bool(raw.get("delay_on")),
                bool(raw.get("paused")),
                bool(raw["sp_on"]) if "sp_on" in raw else True,
                _int(raw["sp_delay_set"]) if "sp_delay_set" in raw else 1,
                bool(raw["sp_delay_on"]) if "sp_delay_on" in raw else False,
            ),
        )
        count += 1
    return count


def sync() -> int:
    import psycopg

    conn = _connect("app_password", "mom_strategy", autocommit=False)
    run_id = None
    try:
        _apply_schema(conn)
        conn.commit()
        row = conn.execute(
            "INSERT INTO sync_runs (started_at) VALUES (now()) RETURNING id"
        ).fetchone()
        run_id = row[0]
        conn.commit()
        orders = 0
        for path in _follow_logs():
            orders += _ingest_file(conn, path)
        sources = _sync_sources(conn)
        signals = _sync_signals(conn)
        mirrors = _sync_mirror(conn)
        detail = "follow_lines=%s source_orders=%s signal_runs=%s mirror=%s" % (
            orders,
            sources,
            signals,
            mirrors,
        )
        conn.execute(
            "UPDATE sync_runs SET finished_at = now(), ok = true, detail = %s WHERE id = %s",
            (detail, run_id),
        )
        conn.commit()
        _note(detail)
    except psycopg.Error as exc:
        _note("sync failed: %s" % exc.__class__.__name__)
        if run_id is not None:
            try:
                conn.rollback()
                conn.execute(
                    "UPDATE sync_runs SET finished_at = now(), ok = false, detail = %s WHERE id = %s",
                    (exc.__class__.__name__, run_id),
                )
                conn.commit()
            except psycopg.Error:
                pass
        return 1
    finally:
        conn.close()
    return 0


def main(argv: list[str]) -> int:
    set_low_priority()
    now = datetime.now()
    if session_soon(now):
        _note("skip, market session or session soon")
        return 0
    if "--bootstrap" in argv:
        return bootstrap()
    return sync()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
