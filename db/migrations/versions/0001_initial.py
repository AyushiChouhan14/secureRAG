"""Initial schema, row level security, and grants.

Revision ID: 0001
Revises:
Create Date: 2026-12-10
"""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _run(filename: str) -> None:
    """Run a SQL file as one script.

    psycopg prepares statements by default, and a prepared statement cannot
    hold more than one command. prepare=False is what allows the whole file.
    """
    sql = Path(__file__).with_name(filename).read_text()
    connection = op.get_bind()
    raw = connection.connection.driver_connection
    with raw.cursor() as cursor:
        cursor.execute(sql, prepare=False)


def upgrade() -> None:
    _run("0001_init.sql")


def downgrade() -> None:
    _run("0001_down.sql")
