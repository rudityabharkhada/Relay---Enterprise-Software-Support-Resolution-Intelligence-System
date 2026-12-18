import json
import os
from vector_store import index
import re
import sqlite3
from pathlib import Path
from contextlib import contextmanager, nullcontext
from threading import Lock
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

ROOT = Path(__file__).resolve().parent

class PostgresDatabase:
    """Use the app's positional SQL parameters with psycopg."""
    postgres = True

    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        return self.connection.execute(sql.replace("?", "%s"), params)

    def executemany(self, sql, rows):
        with self.connection.cursor() as cursor:
            cursor.executemany(sql.replace("?", "%s"), rows)


_pools = {}
_pool_lock = Lock()


def postgres_pool(target):
    with _pool_lock:
        if target not in _pools:
            _pools[target] = ConnectionPool(
                target, min_size=1, max_size=8, timeout=15, max_idle=120,
                # A suspended function can outlive the connection held by its pool.
                check=ConnectionPool.check_connection,
                kwargs={"row_factory": dict_row, "connect_timeout": 15, "prepare_threshold": None},
                open=True,
            )
        return _pools[target]


def close_pools():
    with _pool_lock:
        for pool in _pools.values():
            pool.close()
        _pools.clear()


def batch(db):
    return db.connection.pipeline() if getattr(db, "postgres", False) else nullcontext()


def begin_write(db, ticket=None):
    if getattr(db, "postgres", False):
        if ticket is not None:
            db.execute("SELECT ticket_id FROM support_tickets WHERE ticket_id=? FOR UPDATE", (ticket,))
    else:
        db.execute("BEGIN IMMEDIATE")


@contextmanager
def database():
    target = os.getenv("SUPPORT_DB", str(ROOT / "support.sqlite3"))
    if target.startswith(("postgresql://", "postgres://")):
        with postgres_pool(target).connection() as connection:
            yield PostgresDatabase(connection)
        return
    db = sqlite3.connect(target, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        with db:
            yield db
    finally:
        db.close()

def initialize():
    with database() as db:
        pg = getattr(db, "postgres", False)
        if pg:
            db.execute("SELECT pg_advisory_xact_lock(735927341)")
            db.execute("CREATE EXTENSION IF NOT EXISTS vector")
            exists = db.execute("SELECT to_regclass('turns') AS name").fetchone()["name"]
        else:
            db.execute("PRAGMA journal_mode=WAL")
            begin_write(db)
            exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='turns'").fetchone()
        if exists:
            migrate(db)
            return
        source = (ROOT / "capstone_software_support_dataset.md").read_text()
        for sql in re.findall(r"```sql\s*(.*?)```", source, re.S):
            db.execute(sql.strip() if pg else sql.strip().replace("SERIAL PRIMARY KEY", "INTEGER PRIMARY KEY"))
        db.execute("ALTER TABLE support_tickets ADD COLUMN subject TEXT DEFAULT ''")
        db.execute("UPDATE support_tickets SET subject=CASE ticket_id WHEN 1 THEN 'API integration failures' WHEN 2 THEN 'Elevated regional latency' ELSE 'Security alert investigation' END")
        if pg:
            for table, key in (("customers", "customer_id"), ("support_tickets", "ticket_id"),
                               ("incident_logs", "incident_id"), ("knowledge_article_usage", "article_id")):
                db.execute(f"SELECT setval(pg_get_serial_sequence(?, ?), max({key})) FROM {table}", (table, key))
        identity = "SERIAL" if pg else "INTEGER"
        db.execute(f"""CREATE TABLE turns(id {identity} PRIMARY KEY,ticket INTEGER REFERENCES support_tickets,
                   question TEXT, result TEXT, elapsed_ms REAL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        db.execute(f"""CREATE TABLE audit(id {identity} PRIMARY KEY,ticket INTEGER REFERENCES support_tickets,
                   actor TEXT,event TEXT,note TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("CREATE TABLE sessions(token TEXT PRIMARY KEY,role TEXT,expires BIGINT)")
        migrate(db)

def migrate(db):
    query = ("SELECT column_name AS name FROM information_schema.columns "
             "WHERE table_schema=current_schema() AND table_name='sessions'"
             if getattr(db, "postgres", False) else "PRAGMA table_info(sessions)")
    columns = {r["name"] for r in db.execute(query)}
    if "customer_id" not in columns:
        db.execute("ALTER TABLE sessions ADD COLUMN customer_id INTEGER REFERENCES customers")
        db.execute("DELETE FROM sessions")
    if "auth_mode" not in columns:
        db.execute("ALTER TABLE sessions ADD COLUMN auth_mode TEXT")
    db.execute("CREATE TABLE IF NOT EXISTS model_usage(day TEXT PRIMARY KEY,calls INTEGER NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS ticket_account ON support_tickets(customer_id,ticket_id DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS turns_ticket ON turns(ticket,id)")
    db.execute("CREATE INDEX IF NOT EXISTS audit_ticket ON audit(ticket,id)")
    for migration in sorted((ROOT / "migrations").glob("*.sql")):
        apply_migration(db, migration)
    source=ROOT/"manuals.json"
    index(db,json.loads(source.read_text()),source)

def apply_migration(db, migration):
    db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY NOT NULL)")
    if db.execute("SELECT 1 FROM schema_migrations WHERE name=?", (migration.name,)).fetchone():
        return
    statement = ""
    for line in migration.read_text().splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError(f"Incomplete SQL statement in {migration.name}")
    db.execute("INSERT INTO schema_migrations(name) VALUES (?)", (migration.name,))
