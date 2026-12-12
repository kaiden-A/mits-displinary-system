"""merge staff sessions and counselling branches

Revision ID: d4e5f6a7b8c9
Revises: b2c3d4e5f6a7, c3d4e5f6a7b8
Create Date: 2026-12-12 13:20:00.000000

"""
from typing import Sequence, Union

from alembic import op  # noqa: F401


revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = ('b2c3d4e5f6a7', 'c3d4e5f6a7b8')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
