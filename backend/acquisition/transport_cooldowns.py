"""Share only target and route holds across supervised collector processes."""

from contextlib import closing
import hashlib
import sqlite3
import time


class Cooldowns:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path, timeout=2)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS holds (
                digest BLOB PRIMARY KEY, until REAL NOT NULL, status INTEGER NOT NULL,
                retry TEXT NOT NULL) WITHOUT ROWID""")
            db.execute("DELETE FROM holds WHERE until<=?", (time.time(),))
            db.commit()

    @staticmethod
    def digest(kind, key):
        return hashlib.sha256((kind + "|" + str(key).lower().rstrip(".")).encode()).digest()

    def active(self, kind, key):
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            return db.execute(
                "SELECT until,status,retry FROM holds WHERE digest=? AND until>?", (self.digest(kind, key), time.time())
            ).fetchone()

    def save(self, kind, key, delay, status=0, retry=""):
        now = time.time()
        digest = self.digest(kind, key)
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM holds WHERE until<=?", (now,))
            if db.execute("SELECT COUNT(*) FROM holds").fetchone()[0] >= 8192:
                raise RuntimeError("transport_cooldown_capacity_exhausted")
            db.execute(
                """INSERT INTO holds VALUES(?,?,?,?) ON CONFLICT(digest) DO UPDATE SET
                until=excluded.until,status=excluded.status,retry=excluded.retry WHERE excluded.until>holds.until""",
                (digest, now + delay, status, retry),
            )
