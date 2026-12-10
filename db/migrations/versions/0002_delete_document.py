"""Delete documents the caller cannot read.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-10

Postgres applies the SELECT policy to DELETE as well. An admin who cannot read
a document therefore cannot delete it with a normal DELETE, even though the
DELETE policy allows admins. This function deletes the row and returns only
its id.
"""

from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _run(filename: str) -> None:
    sql = Path(__file__).with_name(filename).read_text()
    connection = op.get_bind()
    raw = connection.connection.driver_connection
    with raw.cursor() as cursor:
        cursor.execute(sql, prepare=False)


def upgrade() -> None:
    _run("0002_delete_document.sql")


def downgrade() -> None:
    _run("0002_down.sql")
