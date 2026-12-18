"""actividad: tipo INTEGRACION_CAMBIO

Revision ID: a9c1e7b3d5f2
Revises: b219adce5108
Create Date: 2026-12-17 00:00:00.000000

Audita lo que cambia la integración servidor a servidor. ALTER TYPE ... ADD VALUE
no puede correr dentro de una transacción -> autocommit_block.
"""
from typing import Sequence, Union

from alembic import op


revision: str = "a9c1e7b3d5f2"
down_revision: Union[str, None] = "b219adce5108"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE tipoactividadenum ADD VALUE IF NOT EXISTS 'INTEGRACION_CAMBIO'")


def downgrade() -> None:
    # Postgres no soporta quitar valores de un enum; downgrade no-op.
    pass
