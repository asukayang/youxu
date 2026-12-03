"""One-off permission is task and time bounded, never a recurring work window."""

from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.execute(
        "CREATE TABLE permits(id text PRIMARY KEY,task_id text NOT NULL REFERENCES tasks ON DELETE CASCADE,start_at timestamptz NOT NULL,end_at timestamptz NOT NULL,CHECK(end_at>start_at))"
    )


def downgrade():
    op.drop_table("permits")
