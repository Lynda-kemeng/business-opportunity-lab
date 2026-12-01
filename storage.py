"""Append-only decision versions backed by SQLite."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DB = Path(os.getenv('LAB_DB_PATH', str(Path(__file__).with_name('decisions.sqlite3'))))


@contextmanager
def connect(session_database=None):
    connection = session_database if session_database is not None else sqlite3.connect(DB)
    try:
        with connection:
            connection.execute(
                'CREATE TABLE IF NOT EXISTS decisions '
                '(id INTEGER PRIMARY KEY, created TEXT NOT NULL, payload TEXT NOT NULL)'
            )
            yield connection
    finally:
        if session_database is None:
            connection.close()


def save(payload, session_database=None):
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    with connect(session_database) as connection:
        parent = payload.get('parent_id')
        if parent is not None and connection.execute(
            'SELECT id FROM decisions WHERE id = ?', (parent,)
        ).fetchone() is None:
            raise ValueError('The source version is no longer available.')
        return connection.execute(
            'INSERT INTO decisions(created,payload) VALUES(?,?)',
            (datetime.now(timezone.utc).isoformat(), encoded),
        ).lastrowid


def history(session_database=None):
    with connect(session_database) as connection:
        records = connection.execute('SELECT id,created,payload FROM decisions ORDER BY id DESC')
        return [(record_id, created, json.loads(payload)) for record_id, created, payload in records]
