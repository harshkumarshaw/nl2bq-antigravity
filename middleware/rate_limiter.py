"""
Rate limiter — sliding window algorithm, SQLite-backed.
Three tiers: per-user/minute, per-user/hour, global/day.

Usage:
    from middleware.rate_limiter import RateLimiter, RateLimitExceeded

    rl = RateLimiter()
    try:
        rl.check_and_record(user_id="user@example.com")
    except RateLimitExceeded as e:
        st.error(str(e))
"""

from __future__ import annotations
import os
import sqlite3
import time
import threading
from dataclasses import dataclass
from pathlib import Path


# ---------------------------------------------------------------------------
# Configuration — edit these to change limits
# ---------------------------------------------------------------------------
RATE_LIMITS = {
    "per_user_per_minute": 10,    # max requests per user in a 60-second window
    "per_user_per_hour":   100,   # max requests per user in a 3600-second window
    "global_per_day":      1000,  # max total requests across all users in 86400-second window
}

DB_PATH = Path.home() / ".nl2bq" / "rate_limit.db"


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------
class RateLimitExceeded(Exception):
    """Raised when any rate limit tier is hit."""
    def __init__(self, tier: str, limit: int, window_seconds: int, retry_after: int):
        self.tier = tier
        self.limit = limit
        self.window_seconds = window_seconds
        self.retry_after = retry_after
        window_label = {60: "minute", 3600: "hour", 86400: "day"}.get(window_seconds, f"{window_seconds}s")
        super().__init__(
            f"Rate limit exceeded: {tier} — {limit} requests per {window_label}. "
            f"Please wait {retry_after} seconds before trying again."
        )


# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------
class RateLimiter:
    """
    Sliding window rate limiter backed by SQLite.
    Thread-safe via a module-level lock.
    """

    _lock = threading.Lock()

    def __init__(self, db_path: Path = DB_PATH, limits: dict | None = None):
        self.db_path = db_path
        self.limits = limits or RATE_LIMITS
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def check_and_record(self, user_id: str) -> None:
        """
        Check all rate limit tiers for user_id.
        Records the request if all tiers pass.
        Raises RateLimitExceeded on the first exceeded tier.
        """
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                self._purge_old(conn, now)
                self._check_tier(conn, user_id, now, "per_user_per_minute", 60,    self.limits["per_user_per_minute"])
                self._check_tier(conn, user_id, now, "per_user_per_hour",   3600,  self.limits["per_user_per_hour"])
                self._check_global(conn, now, 86400, self.limits["global_per_day"])
                # All checks passed — record the request
                conn.execute(
                    "INSERT INTO requests (user_id, ts) VALUES (?, ?)",
                    (user_id, now),
                )
                conn.commit()
            finally:
                conn.close()

    def get_usage_report(self, user_id: str) -> dict:
        """Return current window counts for all tiers for a given user."""
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                self._purge_old(conn, now)
                minute_count = conn.execute(
                    "SELECT COUNT(*) FROM requests WHERE user_id=? AND ts > ?",
                    (user_id, now - 60),
                ).fetchone()[0]
                hour_count = conn.execute(
                    "SELECT COUNT(*) FROM requests WHERE user_id=? AND ts > ?",
                    (user_id, now - 3600),
                ).fetchone()[0]
                global_count = conn.execute(
                    "SELECT COUNT(*) FROM requests WHERE ts > ?",
                    (now - 86400,),
                ).fetchone()[0]
                return {
                    "user_id":            user_id,
                    "per_user_per_minute": {"used": minute_count, "limit": self.limits["per_user_per_minute"]},
                    "per_user_per_hour":   {"used": hour_count,   "limit": self.limits["per_user_per_hour"]},
                    "global_per_day":      {"used": global_count, "limit": self.limits["global_per_day"]},
                }
            finally:
                conn.close()

    def reset_all(self) -> None:
        """Delete all rate limit records. Use for testing."""
        with self._lock:
            conn = self._connect()
            conn.execute("DELETE FROM requests")
            conn.commit()
            conn.close()

    def reset_user(self, user_id: str) -> None:
        """Delete rate limit records for a specific user. Use for testing."""
        with self._lock:
            conn = self._connect()
            conn.execute("DELETE FROM requests WHERE user_id=?", (user_id,))
            conn.commit()
            conn.close()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS requests (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT    NOT NULL,
                ts      REAL    NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_user_ts ON requests (user_id, ts)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ts ON requests (ts)")
        conn.commit()
        conn.close()

    def _purge_old(self, conn: sqlite3.Connection, now: float) -> None:
        """Remove records older than the longest window (1 day) to keep the DB small."""
        conn.execute("DELETE FROM requests WHERE ts < ?", (now - 86400,))

    def _check_tier(
        self,
        conn: sqlite3.Connection,
        user_id: str,
        now: float,
        tier: str,
        window: int,
        limit: int,
    ) -> None:
        count = conn.execute(
            "SELECT COUNT(*) FROM requests WHERE user_id=? AND ts > ?",
            (user_id, now - window),
        ).fetchone()[0]
        if count >= limit:
            # Find when the oldest request in this window expires
            oldest = conn.execute(
                "SELECT MIN(ts) FROM requests WHERE user_id=? AND ts > ?",
                (user_id, now - window),
            ).fetchone()[0]
            retry_after = max(1, int(window - (now - oldest)))
            raise RateLimitExceeded(tier, limit, window, retry_after)

    def _check_global(
        self,
        conn: sqlite3.Connection,
        now: float,
        window: int,
        limit: int,
    ) -> None:
        count = conn.execute(
            "SELECT COUNT(*) FROM requests WHERE ts > ?",
            (now - window,),
        ).fetchone()[0]
        if count >= limit:
            oldest = conn.execute(
                "SELECT MIN(ts) FROM requests WHERE ts > ?",
                (now - window,),
            ).fetchone()[0]
            retry_after = max(1, int(window - (now - oldest)))
            raise RateLimitExceeded("global_per_day", limit, window, retry_after)
