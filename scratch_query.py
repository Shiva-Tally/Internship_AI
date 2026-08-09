import sqlite3
with sqlite3.connect("db/coa_cache.db") as conn:
    print(conn.execute("SELECT name FROM stock_items WHERE parent_group = 'Polymold Item' LIMIT 5").fetchall())
