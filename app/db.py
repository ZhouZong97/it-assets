import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


def db_path():
    return Path(os.environ.get("ASSET_DB_PATH", "data/assets.db"))


@contextmanager
def connection():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 10000")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db():
    with connection() as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript("""
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            is_superadmin INTEGER NOT NULL DEFAULT 0 CHECK(is_superadmin IN (0,1)),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            admin_id INTEGER NOT NULL REFERENCES admins(id) ON DELETE CASCADE,
            csrf_token TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS cities (
            name TEXT PRIMARY KEY,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS assets (
            id INTEGER PRIMARY KEY,
            asset_no TEXT NOT NULL UNIQUE,
            sn TEXT,
            category TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT '',
            region TEXT NOT NULL,
            assignee TEXT NOT NULL DEFAULT '',
            checkout_region TEXT NOT NULL DEFAULT '',
            issued_at TEXT,
            feishu_user_id TEXT,
            purchase_date TEXT,
            purchase_price TEXT,
            supplier TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL CHECK(status IN ('空闲','领用','维修中','已报废')),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS asset_events (
            id INTEGER PRIMARY KEY,
            asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE RESTRICT,
            event_type TEXT NOT NULL CHECK(event_type IN ('建档','初始领用','领用','归还','转交','状态修改','资料修改')),
            from_assignee TEXT NOT NULL DEFAULT '',
            to_assignee TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            admin_id INTEGER REFERENCES admins(id) ON DELETE SET NULL,
            admin_name TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_events_asset ON asset_events(asset_id, id DESC);
        CREATE TRIGGER IF NOT EXISTS asset_events_no_update BEFORE UPDATE ON asset_events
        BEGIN SELECT RAISE(ABORT, 'asset history is immutable'); END;
        CREATE TRIGGER IF NOT EXISTS asset_events_no_delete BEFORE DELETE ON asset_events
        BEGIN SELECT RAISE(ABORT, 'asset history is immutable'); END;
        """)
        columns = {row[1] for row in con.execute("PRAGMA table_info(assets)")}
        if "issued_at" not in columns:
            # SQLite cannot replace an existing CHECK constraint in place. Keep IDs,
            # admin accounts, sessions and immutable history while rebuilding assets.
            con.execute("PRAGMA foreign_keys = OFF")
            try:
                con.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE assets_new (
                    id INTEGER PRIMARY KEY,
                    asset_no TEXT NOT NULL UNIQUE,
                    sn TEXT,
                    category TEXT NOT NULL,
                    model TEXT NOT NULL DEFAULT '',
                    region TEXT NOT NULL,
                    assignee TEXT NOT NULL DEFAULT '',
                    checkout_region TEXT NOT NULL DEFAULT '',
                    issued_at TEXT,
                    feishu_user_id TEXT,
                    purchase_date TEXT,
                    purchase_price TEXT,
                    supplier TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL CHECK(status IN ('空闲','领用','维修中','已报废')),
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                INSERT INTO assets_new(id,asset_no,sn,category,model,region,assignee,feishu_user_id,
                    purchase_date,purchase_price,supplier,status,notes,created_at,updated_at)
                SELECT id,asset_no,sn,category,model,region,assignee,feishu_user_id,
                    purchase_date,purchase_price,supplier,
                    CASE status WHEN '库存中' THEN '空闲' WHEN '使用中' THEN '领用' ELSE status END,
                    notes,created_at,updated_at FROM assets;
                DROP TABLE assets;
                ALTER TABLE assets_new RENAME TO assets;
                COMMIT;
                """)
            except Exception:
                con.rollback()
                raise
            finally:
                con.execute("PRAGMA foreign_keys = ON")
        event_columns = {row[1] for row in con.execute("PRAGMA table_info(asset_events)")}
        for name, declaration in (("city", "TEXT NOT NULL DEFAULT ''"), ("checkout_region", "TEXT NOT NULL DEFAULT ''"), ("issued_at", "TEXT")):
            if name not in event_columns:
                con.execute(f"ALTER TABLE asset_events ADD COLUMN {name} {declaration}")
        con.executescript("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_assets_sn ON assets(sn) WHERE sn IS NOT NULL AND sn != '';
        CREATE INDEX IF NOT EXISTS idx_assets_assignee ON assets(assignee);
        CREATE INDEX IF NOT EXISTS idx_assets_region ON assets(region);
        CREATE INDEX IF NOT EXISTS idx_assets_category ON assets(category);
        CREATE INDEX IF NOT EXISTS idx_assets_purchase_date ON assets(purchase_date);
        CREATE INDEX IF NOT EXISTS idx_assets_issued_at ON assets(issued_at);
        """)
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version < 2:
            raw_cities = os.environ.get("ASSET_DEFAULT_CITIES", "北京,上海")
            default_cities = [c.strip() for c in raw_cities.replace("，", ",").split(",") if c.strip()]
            for city in default_cities:
                con.execute("INSERT OR IGNORE INTO cities(name) VALUES(?)", (city,))
            con.execute("INSERT OR IGNORE INTO cities(name) SELECT DISTINCT region FROM assets WHERE region != ''")
            con.execute("PRAGMA user_version = 2")
        admin_columns = {row[1] for row in con.execute("PRAGMA table_info(admins)")}
        if "is_superadmin" not in admin_columns:
            con.execute("ALTER TABLE admins ADD COLUMN is_superadmin INTEGER NOT NULL DEFAULT 0 CHECK(is_superadmin IN (0,1))")
        if "is_active" not in admin_columns:
            con.execute("ALTER TABLE admins ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))")
        if version < 3:
            con.execute("UPDATE admins SET is_superadmin=1 WHERE username='admin'")
            con.execute("PRAGMA user_version = 3")
        event_schema = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='asset_events'").fetchone()[0]
        if "状态修改" not in event_schema:
            con.commit()
            con.execute("PRAGMA foreign_keys = OFF")
            try:
                con.executescript("""
                BEGIN IMMEDIATE;
                DROP TRIGGER IF EXISTS asset_events_no_update;
                DROP TRIGGER IF EXISTS asset_events_no_delete;
                CREATE TABLE asset_events_new (
                    id INTEGER PRIMARY KEY,
                    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE RESTRICT,
                    event_type TEXT NOT NULL CHECK(event_type IN ('建档','初始领用','领用','归还','转交','状态修改','资料修改')),
                    from_assignee TEXT NOT NULL DEFAULT '',
                    to_assignee TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    admin_id INTEGER REFERENCES admins(id) ON DELETE SET NULL,
                    admin_name TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    city TEXT NOT NULL DEFAULT '',
                    checkout_region TEXT NOT NULL DEFAULT '',
                    issued_at TEXT
                );
                INSERT INTO asset_events_new(id,asset_id,event_type,from_assignee,to_assignee,note,
                    admin_id,admin_name,created_at,city,checkout_region,issued_at)
                SELECT id,asset_id,event_type,from_assignee,to_assignee,note,
                    admin_id,admin_name,created_at,city,checkout_region,issued_at FROM asset_events;
                DROP TABLE asset_events;
                ALTER TABLE asset_events_new RENAME TO asset_events;
                CREATE INDEX idx_events_asset ON asset_events(asset_id, id DESC);
                CREATE TRIGGER asset_events_no_update BEFORE UPDATE ON asset_events
                BEGIN SELECT RAISE(ABORT, 'asset history is immutable'); END;
                CREATE TRIGGER asset_events_no_delete BEFORE DELETE ON asset_events
                BEGIN SELECT RAISE(ABORT, 'asset history is immutable'); END;
                COMMIT;
                """)
            except Exception:
                con.rollback()
                raise
            finally:
                con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA user_version = 4")
        violations = con.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError("数据库迁移后外键检查失败")
