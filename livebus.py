"""
livebus.py - (1.4) live board updates across several server processes and machines, without Redis.

Version 1.3 woke the open WebSockets of the same process at once, and other processes only noticed a change when they
read the events table again (up to 2 seconds later). With PostgreSQL, version 1.4 uses the database itself as the
message broker:

    a change   ->  SELECT pg_notify('taskflow_live', '<workspace>') inside the same transaction
                   (PostgreSQL delivers it only if the transaction commits)
    every process keeps one extra connection that runs LISTEN taskflow_live; a message wakes its WebSockets at once

So Gunicorn can run several workers, and Fly.io several machines, and every open board still updates at once.
With SQLite (one computer, one process) nothing is needed: the in-process signal is enough.

1.4 launch part: LISTEN needs a direct connection. When the database only allows pooled connections (PgBouncer in
transaction mode, some hosted plans), the Listener fails again and again. After 3 failures in a row it hands over to
the Poller: one light query per second (SELECT MAX(id) FROM events) through the normal connection, and a wake-up when
the number grows. LIVE_MODE=poll starts the Poller at once.
"""

import logging
import threading
import time

CHANNEL = "taskflow_live"


def direct_url(url):
    """LISTEN needs a direct connection: a connection pooler in transaction mode (Neon "-pooler" host, PgBouncer)
    does not pass notifications on. The direct host of Neon is the same name without "-pooler"."""
    url = url.replace("postgres://", "postgresql://", 1)
    return url.replace("-pooler.", ".", 1)


def publish(con, ws):
    """Call inside the transaction that wrote the event."""
    if getattr(con, "is_postgres", False):
        con.execute("SELECT pg_notify(?, ?)", (CHANNEL, str(ws or "")))


class Poller:
    """Fallback without LISTEN: latest() returns the newest event id; wake() is called when it grows."""

    def __init__(self, latest, wake, interval=1.0):
        self.latest, self.wake, self.interval = latest, wake, interval
        self.last = None
        self.woken = 0
        self.running = False
        self.thread = None

    def run_once(self):
        try:
            cur = self.latest()
        except Exception:                        # database busy or restarting: try at the next tick
            return False
        grew = self.last is not None and cur > self.last
        self.last = cur
        if grew:
            self.woken += 1
            self.wake()
        return grew

    def _loop(self):
        while self.running:
            self.run_once()
            time.sleep(self.interval)

    def start(self):
        if self.thread:
            return self
        self.running = True
        self.thread = threading.Thread(target=self._loop, name="taskflow-livepoll", daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.running = False


class Listener:
    """One background thread per process. connect() returns a raw psycopg connection with autocommit on.
    fallback: a Poller that takes over after MAX_FAILURES failed connections in a row."""

    MAX_FAILURES = 3

    def __init__(self, connect, wake, retry_seconds=5, fallback=None, on_mode=None):
        self.connect, self.wake, self.retry = connect, wake, retry_seconds
        self.fallback, self.on_mode = fallback, on_mode
        self.failures = 0
        self.mode = "listen"
        self.received = 0
        self.running = False
        self.thread = None

    def run_once(self, conn, max_messages=None):
        """LISTEN and wake the local WebSockets for every message (until max_messages, for tests)."""
        conn.execute(f"LISTEN {CHANNEL}")
        for _n in conn.notifies():
            self.received += 1
            self.wake()
            if max_messages and self.received >= max_messages:
                return

    def step(self):
        """One try: listen until the connection breaks. Returns False when it is time to fall back to polling."""
        try:
            conn = self.connect()
        except Exception:                        # the database restarted, network, no direct connection ...
            self.failures += 1
            if self.fallback is not None and self.failures >= self.MAX_FAILURES:
                self.mode = "poll"
                self.running = False
                self.fallback.start()
                if self.on_mode:
                    self.on_mode("poll")
                return False
            return True
        self.failures = 0
        try:
            self.run_once(conn)
        except Exception:
            logging.getLogger(__name__).debug("Background operation failed", exc_info=True)
        finally:
            try:
                conn.close()
            except Exception:
                logging.getLogger(__name__).debug("Background operation failed", exc_info=True)
        return True

    def _loop(self):
        while self.running:
            if not self.step():
                return
            time.sleep(self.retry if self.failures else 0)

    def start(self):
        if self.thread:
            return self
        self.running = True
        self.thread = threading.Thread(target=self._loop, name="taskflow-livebus", daemon=True)
        self.thread.start()
        return self
