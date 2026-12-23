"""moodle_sync: clave de envío y nombre para la devolución (integración)

Revision ID: c4d8a2f6e1b9
Revises: a9c1e7b3d5f2
Create Date: 2026-12-23 12:00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4d8a2f6e1b9"
down_revision: Union[str, None] = "a9c1e7b3d5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("moodle_sync", sa.Column("clave_envio", sa.String(36), nullable=True))
    op.add_column(
        "moodle_sync", sa.Column("nombre_para_devolucion", sa.String(150), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("moodle_sync", "nombre_para_devolucion")
    op.drop_column("moodle_sync", "clave_envio")
