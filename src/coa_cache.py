import os
import sqlite3
from contextlib import closing
from datetime import datetime
from typing import List, Tuple, Dict, Any

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "db", "coa_cache.db")

def get_connection(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Returns a SQLite connection and ensures the parent directory exists."""
    db_dir = os.path.dirname(db_path)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)
    
    conn = sqlite3.connect(db_path)
    # Enable Dict/Row-like access
    conn.row_factory = sqlite3.Row
    return conn

def init_db(db_path: str = DEFAULT_DB_PATH) -> None:
    """Initializes the database schema if it doesn't already exist."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            cursor = conn.cursor()
            
            # 1. Ledgers table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS ledgers (
                    name TEXT PRIMARY KEY,
                    parent_group TEXT NOT NULL,
                    closing_balance REAL,
                    is_revenue INTEGER DEFAULT 0
                )
            """)
            
            # 2. Stock Items table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS stock_items (
                    name TEXT PRIMARY KEY,
                    parent_group TEXT NOT NULL,
                    standard_rate REAL,
                    uom TEXT
                )
            """)
            
            # 3. Groups table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS groups (
                    name TEXT PRIMARY KEY,
                    parent_group TEXT
                )
            """)
            
            # 4. Sync Metadata table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sync_metadata (
                    company_name TEXT PRIMARY KEY,
                    last_sync_timestamp TEXT,
                    ledger_count INTEGER DEFAULT 0,
                    stock_item_count INTEGER DEFAULT 0,
                    last_alter_id INTEGER DEFAULT 0
                )
            """)
            
            # Migration to add column if db already exists
            try:
                cursor.execute("ALTER TABLE sync_metadata ADD COLUMN last_alter_id INTEGER DEFAULT 0")
            except sqlite3.OperationalError:
                pass # Column already exists

def update_ledgers(ledgers: List[Dict[str, Any]], clear_existing: bool = True, db_path: str = DEFAULT_DB_PATH) -> None:
    """Updates the ledgers table in a single transaction. Overwrites existing ledgers."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            cursor = conn.cursor()
            if clear_existing:
                cursor.execute("DELETE FROM ledgers")
            
            insert_data = [
                (
                    l["name"], 
                    l.get("parent_group", ""), 
                    l.get("closing_balance"), 
                    1 if l.get("is_revenue", False) else 0
                )
                for l in ledgers
            ]
            
            cursor.executemany(
                "INSERT OR REPLACE INTO ledgers (name, parent_group, closing_balance, is_revenue) VALUES (?, ?, ?, ?)",
                insert_data
            )

def update_stock_items(stock_items: List[Dict[str, Any]], clear_existing: bool = True, db_path: str = DEFAULT_DB_PATH) -> None:
    """Updates the stock_items table in a single transaction. Overwrites existing items."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            cursor = conn.cursor()
            if clear_existing:
                cursor.execute("DELETE FROM stock_items")
            
            insert_data = [
                (
                    si["name"], 
                    si.get("parent_group", ""), 
                    si.get("standard_rate"), 
                    si.get("uom", "")
                )
                for si in stock_items
            ]
            
            cursor.executemany(
                "INSERT OR REPLACE INTO stock_items (name, parent_group, standard_rate, uom) VALUES (?, ?, ?, ?)",
                insert_data
            )

def update_groups(groups: List[Dict[str, Any]], clear_existing: bool = True, db_path: str = DEFAULT_DB_PATH) -> None:
    """Updates the groups table in a single transaction. Overwrites existing groups."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            cursor = conn.cursor()
            if clear_existing:
                cursor.execute("DELETE FROM groups")
            
            insert_data = [
                (g["name"], g.get("parent_group"))
                for g in groups
            ]
            
            cursor.executemany(
                "INSERT OR REPLACE INTO groups (name, parent_group) VALUES (?, ?)",
                insert_data
            )

def update_sync_metadata(company_name: str, ledger_count: int, stock_item_count: int, last_alter_id: int = 0, db_path: str = DEFAULT_DB_PATH) -> None:
    """Updates the last sync timestamp and entity counts for a company."""
    with closing(get_connection(db_path)) as conn:
        with conn:
            cursor = conn.cursor()
            now_str = datetime.now().isoformat()
            cursor.execute(
                """
                INSERT INTO sync_metadata (company_name, last_sync_timestamp, ledger_count, stock_item_count, last_alter_id)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(company_name) DO UPDATE SET
                    last_sync_timestamp=excluded.last_sync_timestamp,
                    ledger_count=excluded.ledger_count,
                    stock_item_count=excluded.stock_item_count,
                    last_alter_id=excluded.last_alter_id
                """,
                (company_name, now_str, ledger_count, stock_item_count, last_alter_id)
            )

def get_all_ledgers(db_path: str = DEFAULT_DB_PATH) -> List[str]:
    """Retrieves all ledger names from the cache."""
    with closing(get_connection(db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM ledgers")
        return [row[0] for row in cursor.fetchall()]

def get_all_stock_items(db_path: str = DEFAULT_DB_PATH) -> List[str]:
    """Retrieves all stock item names and unique parent group names from the cache."""
    with closing(get_connection(db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM stock_items")
        items = [row[0] for row in cursor.fetchall()]
        
        cursor.execute("SELECT DISTINCT parent_group FROM stock_items WHERE parent_group IS NOT NULL AND parent_group != ''")
        groups = [row[0] for row in cursor.fetchall()]
        
        return list(set(items + groups))

def get_all_groups(db_path: str = DEFAULT_DB_PATH) -> List[str]:
    """Retrieves all group names from the cache."""
    with closing(get_connection(db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM groups")
        return [row[0] for row in cursor.fetchall()]

def get_sync_status(company_name: str, db_path: str = DEFAULT_DB_PATH) -> Dict[str, Any]:
    """Retrieves the sync statistics for a company name."""
    with closing(get_connection(db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM sync_metadata WHERE company_name = ?", (company_name,))
        row = cursor.fetchone()
        if row:
            return dict(row)
        return {}
