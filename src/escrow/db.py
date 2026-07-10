"""SQLite schema + connection helper. Single file, no migrations — hackathon scope."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager

DB_PATH = os.environ.get("ESCROW_DB", "escrow.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    pubkey TEXT PRIMARY KEY,
    label  TEXT,
    balance INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS escrows (
    id          TEXT PRIMARY KEY,
    payer       TEXT NOT NULL,
    payee       TEXT NOT NULL,
    arbiter     TEXT NOT NULL,
    amount      INTEGER NOT NULL,
    task        TEXT NOT NULL,
    deadline    INTEGER NOT NULL,
    state       TEXT NOT NULL,
    head_hash   TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    escrow_id  TEXT NOT NULL,
    seq        INTEGER NOT NULL,
    event_hash TEXT NOT NULL,
    prev_hash  TEXT NOT NULL,
    kind       TEXT NOT NULL,
    actor      TEXT NOT NULL,
    payload    TEXT NOT NULL,
    signature  TEXT NOT NULL,
    ts         INTEGER NOT NULL,
    PRIMARY KEY (escrow_id, seq)
);
"""


def init_db() -> None:
    with connect() as cx:
        cx.executescript(SCHEMA)


@contextmanager
def connect():
    cx = sqlite3.connect(DB_PATH)
    cx.row_factory = sqlite3.Row
    try:
        yield cx
        cx.commit()
    finally:
        cx.close()
