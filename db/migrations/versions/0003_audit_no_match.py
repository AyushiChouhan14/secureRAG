"""Let an audit row record a retrieval that matched nothing.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-10
"""

from pathlib import Path

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _run(filename: str) -> None:
    sql = Path(__file__).with_name(filename).read_text()
    connection = op.get_bind()
    raw = connection.connection.driver_connection
    with raw.cursor() as cursor:
        cursor.execute(sql, prepare=False)


def upgrade() -> None:
    _run("0003_audit_no_match.sql")


def downgrade() -> None:
    _run("0003_down.sql")
