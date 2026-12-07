import sys
sys.path.insert(0, '.')
import sqlite3

# Test the schema evolution
conn = sqlite3.connect(':memory:')
cursor = conn.cursor()

# Step 1: Create schema_migrations table
cursor.execute('''
    CREATE TABLE schema_migrations (
        version INTEGER PRIMARY KEY,
        applied_at TEXT NOT NULL
    )
''')

# Step 2: Create tasks table (v1)
cursor.execute('''
    CREATE TABLE tasks (
        task_id TEXT PRIMARY KEY,
        task_type TEXT NOT NULL,
        payload TEXT NOT NULL,
        priority INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 3,
        retry_delay_seconds REAL NOT NULL DEFAULT 60.0,
        next_attempt_at TEXT,
        deadline TEXT,
        tags TEXT,
        error_message TEXT,
        result TEXT,
        locked_by TEXT,
        locked_at TEXT,
        updated_at TEXT NOT NULL
    )
''')

# Step 3: Add indexes (v2)
cursor.execute('CREATE INDEX IF NOT EXISTS idx_tasks_status_priority ON tasks (status, priority)')

# Step 4: Add workflow_id (v3)
cursor.execute('ALTER TABLE tasks ADD COLUMN workflow_id TEXT')
cursor.execute('CREATE INDEX IF NOT EXISTS idx_tasks_workflow_id ON tasks (workflow_id)')

# Get final schema
cursor.execute('PRAGMA table_info(tasks)')
cols = cursor.fetchall()
print('Final schema columns:', len(cols))
for i, c in enumerate(cols):
    print(f'{i}: {c[1]}')
conn.close()