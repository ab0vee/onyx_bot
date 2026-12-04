import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS leads (
                    id INTEGER PRIMARY KEY,
                    submission_key TEXT NOT NULL UNIQUE,
                    client_id INTEGER NOT NULL,
                    client_name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    car TEXT NOT NULL,
                    service TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new'
                        CHECK (status IN ('new', 'working', 'agreed', 'unreachable')),
                    assignee_id INTEGER,
                    assignee_name TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS notifications (
                    lead_id INTEGER NOT NULL REFERENCES leads(id),
                    admin_id INTEGER NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt INTEGER NOT NULL DEFAULT 0,
                    sent_at TEXT,
                    PRIMARY KEY (lead_id, admin_id)
                );
                CREATE INDEX IF NOT EXISTS notifications_due
                    ON notifications(next_attempt) WHERE sent_at IS NULL;
                CREATE TABLE IF NOT EXISTS admin_onboarding (
                    admin_id INTEGER PRIMARY KEY
                );
                CREATE TABLE IF NOT EXISTS deleted_lead_numbers (id INTEGER PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS deleted_work_numbers (id INTEGER PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS works (
                    id INTEGER PRIMARY KEY,
                    service_id INTEGER NOT NULL,
                    description TEXT NOT NULL,
                    before_photo TEXT NOT NULL,
                    after_photo TEXT NOT NULL,
                    published INTEGER NOT NULL DEFAULT 1
                );
            """)
            connection.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(leads)")}
            if "client_username" not in columns:
                connection.execute("ALTER TABLE leads ADD COLUMN client_username TEXT")
            if "completed_at" not in columns:
                connection.execute("ALTER TABLE leads ADD COLUMN completed_at TEXT")

    def admin_has_seen_intro(self, admin_id: int) -> bool:
        with self.connect() as connection:
            return connection.execute(
                "SELECT 1 FROM admin_onboarding WHERE admin_id = ?", (admin_id,)
            ).fetchone() is not None

    def mark_admin_intro_seen(self, admin_id: int):
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO admin_onboarding (admin_id) VALUES (?) ON CONFLICT(admin_id) DO NOTHING",
                (admin_id,),
            )

    def create_lead(self, key, client_id, name, phone, car, service, admin_ids, *, username=None):
        with self.connect() as connection:
            inserted = connection.execute(
                """INSERT INTO leads (id, submission_key, client_id, client_name, phone, car, service, client_username)
                   VALUES (1 + MAX(COALESCE((SELECT MAX(id) FROM leads), 0),
                                   COALESCE((SELECT MAX(id) FROM deleted_lead_numbers), 0)),
                           ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(submission_key) DO NOTHING""",
                (key, client_id, name, phone, car, service, username),
            )
            if not inserted.rowcount:
                return connection.execute(
                    "SELECT id FROM leads WHERE submission_key = ?", (key,)
                ).fetchone()["id"]
            lead_id = inserted.lastrowid
            connection.executemany(
                "INSERT INTO notifications (lead_id, admin_id) VALUES (?, ?)",
                ((lead_id, admin_id) for admin_id in admin_ids),
            )
            return lead_id

    def lead(self, lead_id):
        with self.connect() as connection:
            return connection.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()

    def leads(self, before=None):
        with self.connect() as connection:
            return connection.execute(
                """SELECT * FROM leads WHERE id < COALESCE(?, 9223372036854775807)
                   ORDER BY id DESC LIMIT 9""",
                (before,),
            ).fetchall()

    def claim(self, lead_id, admin_id, admin_name):
        with self.connect() as connection:
            return bool(connection.execute(
                """UPDATE leads SET status = 'working', assignee_id = ?, assignee_name = ?
                   WHERE id = ? AND status IN ('new', 'unreachable')""",
                (admin_id, admin_name, lead_id),
            ).rowcount)

    def resolve(self, lead_id, admin_id, status):
        with self.connect() as connection:
            return bool(connection.execute(
                """UPDATE leads SET status = ?
                   WHERE id = ? AND assignee_id = ? AND status = 'working'""",
                (status, lead_id, admin_id),
            ).rowcount)

    def due_notifications(self, admin_ids):
        if not admin_ids:
            return []
        placeholders = ", ".join("?" for _ in admin_ids)
        with self.connect() as connection:
            return connection.execute(
                f"""SELECT leads.*, notifications.admin_id, notifications.attempts
                    FROM notifications JOIN leads ON leads.id = notifications.lead_id
                    WHERE sent_at IS NULL AND next_attempt <= ?
                      AND admin_id IN ({placeholders})
                    ORDER BY next_attempt, lead_id LIMIT 20""",
                (int(time.time()), *admin_ids),
            ).fetchall()

    def complete_lead(self, lead_id, admin_id):
        with self.connect() as connection:
            return bool(connection.execute(
                """UPDATE leads SET completed_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND assignee_id = ? AND status = 'agreed' AND completed_at IS NULL""",
                (lead_id, admin_id),
            ).rowcount)

    def delete_lead(self, lead_id):
        with self.connect() as connection:
            reserved = connection.execute(
                """INSERT INTO deleted_lead_numbers (id)
                   SELECT id FROM leads WHERE id = ?""", (lead_id,)
            )
            if not reserved.rowcount:
                return False
            connection.execute("DELETE FROM notifications WHERE lead_id = ?", (lead_id,))
            connection.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
            return True

    def notification_sent(self, lead_id, admin_id):
        with self.connect() as connection:
            connection.execute(
                """UPDATE notifications SET sent_at = CURRENT_TIMESTAMP
                   WHERE lead_id = ? AND admin_id = ?""",
                (lead_id, admin_id),
            )

    def notification_retry(self, lead_id, admin_id, delay):
        with self.connect() as connection:
            connection.execute(
                """UPDATE notifications SET attempts = attempts + 1, next_attempt = ?
                   WHERE lead_id = ? AND admin_id = ?""",
                (int(time.time()) + delay, lead_id, admin_id),
            )

    def publish_work(self, service_id, description, before_photo, after_photo):
        with self.connect() as connection:
            return connection.execute(
                """INSERT INTO works (id, service_id, description, before_photo, after_photo)
                   VALUES (1 + MAX(COALESCE((SELECT MAX(id) FROM works), 0),
                                   COALESCE((SELECT MAX(id) FROM deleted_work_numbers), 0)),
                           ?, ?, ?, ?)""",
                (service_id, description, before_photo, after_photo),
            ).lastrowid

    def works(self, before=None, limit=9, *, include_hidden=False):
        with self.connect() as connection:
            return connection.execute(
                """SELECT * FROM works WHERE (published = 1 OR ?)
                   AND id < COALESCE(?, 9223372036854775807) ORDER BY id DESC LIMIT ?""",
                (include_hidden, before, limit),
            ).fetchall()

    def hide_work(self, work_id):
        with self.connect() as connection:
            return bool(connection.execute(
                "UPDATE works SET published = 0 WHERE id = ? AND published = 1", (work_id,)
            ).rowcount)

    def work(self, work_id):
        with self.connect() as connection:
            return connection.execute("SELECT * FROM works WHERE id = ?", (work_id,)).fetchone()

    def delete_work(self, work_id):
        with self.connect() as connection:
            deleted = connection.execute("DELETE FROM works WHERE id = ?", (work_id,))
            if not deleted.rowcount:
                return False
            connection.execute("INSERT INTO deleted_work_numbers (id) VALUES (?)", (work_id,))
            return True
