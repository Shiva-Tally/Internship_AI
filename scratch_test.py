import sqlite3
conn = sqlite3.connect('db/coa_cache.db')
cursor = conn.cursor()
cursor.execute("SELECT name FROM stock_items WHERE name LIKE '%ESSAR%'")
print('DB matches:', cursor.fetchall())
