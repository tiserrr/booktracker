"""reads.updated_at: lets a re-import see a read changed in the app (finish, pause, rating)

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("reads") as b:
        b.add_column(sa.Column("updated_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE reads SET updated_at = created_at")


def downgrade() -> None:
    with op.batch_alter_table("reads") as b:
        b.drop_column("updated_at")
