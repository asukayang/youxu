"""Shared account, task, scheduling, AI and notification records."""

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    for ddl in SCHEMA.split(";"):
        if ddl.strip():
            op.execute(ddl)


def downgrade():
    for table in (
        "notices",
        "reminders",
        "messages",
        "candidates",
        "receipts",
        "progress",
        "slots",
        "tasks",
        "sessions",
        "accounts",
    ):
        op.drop_table(table)


SCHEMA = """
CREATE TABLE accounts (username text PRIMARY KEY, password_hash text NOT NULL, prefs jsonb NOT NULL DEFAULT '{}', model_config jsonb);
CREATE TABLE sessions (digest text PRIMARY KEY, owner text NOT NULL REFERENCES accounts, expires timestamptz NOT NULL);
CREATE TABLE tasks (id text PRIMARY KEY, owner text NOT NULL REFERENCES accounts, title text NOT NULL, description text NOT NULL DEFAULT '', status text NOT NULL DEFAULT 'todo' CHECK(status IN ('todo','doing','paused','waiting','done')), due_at timestamptz, due_date date, remaining_minutes integer CHECK(remaining_minutes>=0), estimated_minutes integer CHECK(estimated_minutes>=0), estimate_group text, follow_up_at timestamptz, constraint_note text, immovable boolean NOT NULL DEFAULT false, expected_end timestamptz, version integer NOT NULL DEFAULT 1, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX tasks_owner ON tasks(owner,status);
CREATE TABLE slots (id text PRIMARY KEY, task_id text NOT NULL REFERENCES tasks ON DELETE CASCADE, start_at timestamptz NOT NULL, end_at timestamptz NOT NULL, kind text NOT NULL CHECK(kind IN ('fixed','reference')),CHECK(end_at>start_at));
CREATE INDEX slots_time ON slots(start_at,end_at);
CREATE TABLE progress(id text PRIMARY KEY,task_id text NOT NULL REFERENCES tasks ON DELETE CASCADE,status text NOT NULL,note text NOT NULL,actual_minutes integer,created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE receipts(owner text NOT NULL REFERENCES accounts, request_id text NOT NULL, fingerprint text NOT NULL, result jsonb NOT NULL, PRIMARY KEY(owner,request_id));
CREATE TABLE candidates(id text PRIMARY KEY,owner text NOT NULL REFERENCES accounts, data jsonb NOT NULL, active boolean NOT NULL DEFAULT true,created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE messages(id text PRIMARY KEY,owner text NOT NULL REFERENCES accounts, role text NOT NULL,text text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE reminders(id text PRIMARY KEY,task_id text NOT NULL REFERENCES tasks ON DELETE CASCADE,kind text NOT NULL,at timestamptz NOT NULL,revision integer NOT NULL,step integer NOT NULL DEFAULT 0,active boolean NOT NULL DEFAULT true,processed boolean NOT NULL DEFAULT false);
CREATE INDEX reminders_due ON reminders(at) WHERE active AND NOT processed;
CREATE TABLE notices(id text PRIMARY KEY,reminder_id text NOT NULL UNIQUE REFERENCES reminders ON DELETE CASCADE,text text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),read_at timestamptz,received_at timestamptz);
"""
