"""SQLite storage for users, issues and articles."""
import json
import os
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  email TEXT UNIQUE NOT NULL,
  pw_hash TEXT,
  setup_hash TEXT,
  setup_expires INTEGER,
  failed INTEGER DEFAULT 0,
  locked_until INTEGER DEFAULT 0,
  created INTEGER
);
CREATE TABLE IF NOT EXISTS issues (
  id INTEGER PRIMARY KEY,
  journal TEXT NOT NULL,
  volume INTEGER NOT NULL,
  number INTEGER NOT NULL,
  month TEXT NOT NULL,
  year INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft',
  published_at INTEGER,
  updated INTEGER,
  UNIQUE(journal, volume, number)
);
CREATE TABLE IF NOT EXISTS articles (
  id INTEGER PRIMARY KEY,
  issue_id INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  title TEXT DEFAULT '',
  authors TEXT DEFAULT '[]',
  abstract TEXT DEFAULT '',
  keywords TEXT DEFAULT '',
  refs TEXT DEFAULT '',
  first_page TEXT DEFAULT '',
  last_page TEXT DEFAULT '',
  doi TEXT DEFAULT '',
  received TEXT DEFAULT '',
  revised TEXT DEFAULT '',
  accepted TEXT DEFAULT '',
  published_date TEXT DEFAULT '',
  pdf_file TEXT DEFAULT '',
  pdf_size INTEGER DEFAULT 0,
  pdf_name TEXT DEFAULT '',
  legacy INTEGER DEFAULT 0,
  updated INTEGER,
  UNIQUE(issue_id, seq)
);
CREATE TABLE IF NOT EXISTS log (
  id INTEGER PRIMARY KEY,
  at INTEGER,
  user TEXT,
  action TEXT
);
"""


def path():
    return os.path.join(config.DATA_DIR, "rpublish.sqlite3")


def connect():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    con = sqlite3.connect(path(), timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    return con


@contextmanager
def tx():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init():
    with tx() as con:
        con.executescript(SCHEMA)


def article_dict(row):
    d = dict(row)
    try:
        d["authors"] = json.loads(d.get("authors") or "[]")
    except ValueError:
        d["authors"] = []
    return d
