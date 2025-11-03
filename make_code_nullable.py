import sqlite3, os, sys

DB = r"C:\Users\demma\Desktop\Pulsenotifier\pulsenotifier.db"  # <- adjust if needed
if not os.path.exists(DB):
    print("DB not found at:", DB)
    sys.exit(1)

con = sqlite3.connect(DB)
cur = con.cursor()

cur.execute("PRAGMA foreign_keys=off;")
con.commit()

# Create replacement table with code NULLable
cur.execute("DROP TABLE IF EXISTS telegramlogincode_new;")
cur.execute("""
CREATE TABLE telegramlogincode_new (
  id INTEGER PRIMARY KEY,
  code TEXT,                                    -- now NULLable
  telegram_chat_id TEXT NOT NULL,
  used INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  consumed_at TEXT
);
""")

# Copy data across
cur.execute("""
INSERT INTO telegramlogincode_new (id, code, telegram_chat_id, used, created_at, expires_at, consumed_at)
SELECT id, code, telegram_chat_id, used, created_at, expires_at, consumed_at
FROM telegramlogincode;
""")

# Swap tables
cur.execute("DROP TABLE telegramlogincode;")
cur.execute("ALTER TABLE telegramlogincode_new RENAME TO telegramlogincode;")

# Recreate indexes
cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_telegramlogincode_code ON telegramlogincode (code);")
cur.execute("CREATE INDEX IF NOT EXISTS ix_telegramlogincode_telegram_chat_id ON telegramlogincode (telegram_chat_id);")

con.commit()
cur.execute("PRAGMA foreign_keys=on;")
con.commit()
con.close()
print("Migration complete: code is now NULLable.")
