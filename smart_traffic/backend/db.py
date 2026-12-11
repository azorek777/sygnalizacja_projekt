"""Warstwa danych: SQLite (historia pomiarów, zmian świateł i zdarzeń)."""
import json
import os
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS sensor_readings (ts REAL, approach TEXT, queue INTEGER);
CREATE TABLE IF NOT EXISTS signal_changes  (ts REAL, signals TEXT);
CREATE TABLE IF NOT EXISTS events          (ts REAL, level TEXT, source TEXT, message TEXT);
CREATE INDEX IF NOT EXISTS ix_sensor_ts ON sensor_readings(ts);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);
"""


class Database:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)

    def _exec(self, sql, args=()):
        with self.lock:
            self.conn.execute(sql, args)
            self.conn.commit()

    def _query(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    # -- zapis -------------------------------------------------------------
    def add_reading(self, approach, queue, ts=None):
        self._exec("INSERT INTO sensor_readings VALUES (?,?,?)", (ts or time.time(), approach, queue))

    def add_signal_change(self, signals, ts=None):
        self._exec("INSERT INTO signal_changes VALUES (?,?)", (ts or time.time(), json.dumps(signals)))

    def add_event(self, level, source, message, ts=None):
        self._exec("INSERT INTO events VALUES (?,?,?,?)", (ts or time.time(), level, source, message))

    def prune(self, older_than_s=24 * 3600):
        cut = time.time() - older_than_s
        for t in ("sensor_readings", "signal_changes", "events"):
            self._exec(f"DELETE FROM {t} WHERE ts < ?", (cut,))

    # -- odczyt ------------------------------------------------------------
    def history(self, minutes=10, bucket_s=10):
        """Średnia kolejka na wlotach w przedziałach czasu (do wykresu)."""
        since = time.time() - minutes * 60
        rows = self._query(
            "SELECT CAST(ts / ? AS INTEGER) * ? AS t, approach, AVG(queue) AS q "
            "FROM sensor_readings WHERE ts >= ? GROUP BY t, approach ORDER BY t",
            (bucket_s, bucket_s, since))
        out = {}
        for r in rows:
            out.setdefault(r["t"], {})[r["approach"]] = round(r["q"], 2)
        return [{"ts": t, **v} for t, v in sorted(out.items())]

    def stats(self, minutes=60):
        since = time.time() - minutes * 60
        per = self._query(
            "SELECT approach, AVG(queue) AS avg_queue, MAX(queue) AS max_queue, COUNT(*) AS samples "
            "FROM sensor_readings WHERE ts >= ? GROUP BY approach ORDER BY approach", (since,))
        switches = self._query("SELECT COUNT(*) AS n FROM signal_changes WHERE ts >= ?", (since,))[0]["n"]
        alarms = self._query("SELECT COUNT(*) AS n FROM events WHERE ts >= ? AND level = 'error'", (since,))[0]["n"]
        for p in per:
            p["avg_queue"] = round(p["avg_queue"], 2)
        return {"minutes": minutes, "approaches": per, "signal_changes": switches, "errors": alarms}

    def events(self, limit=50):
        return self._query("SELECT * FROM events ORDER BY ts DESC LIMIT ?", (limit,))
