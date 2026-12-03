"""Durable chat turns and replayable delivery events (business state, not logs)."""

from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.execute("""
        CREATE TABLE chat_runs (
            owner text NOT NULL REFERENCES accounts,
            request_id text NOT NULL,
            fingerprint text NOT NULL,
            user_message_id text NOT NULL REFERENCES messages,
            assistant_message_id text NOT NULL REFERENCES messages,
            status text NOT NULL CHECK(status IN ('running','succeeded','failed')),
            stage text NOT NULL DEFAULT 'accepted',
            attempt integer NOT NULL DEFAULT 1,
            sequence integer NOT NULL DEFAULT 0,
            reasoning text NOT NULL DEFAULT '',
            result jsonb,
            error jsonb,
            started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY(owner,request_id)
        )
    """)
    op.execute("""
        CREATE TABLE chat_events (
            owner text NOT NULL,
            request_id text NOT NULL,
            sequence integer NOT NULL,
            event jsonb NOT NULL,
            PRIMARY KEY(owner,request_id,sequence),
            FOREIGN KEY(owner,request_id) REFERENCES chat_runs ON DELETE CASCADE
        )
    """)


def downgrade():
    op.drop_table("chat_events")
    op.drop_table("chat_runs")
