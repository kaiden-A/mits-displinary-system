"""staff sessions and cached staff roles

Revision ID: c3d4e5f6a7b8
Revises: eef329e83923
Create Date: 2026-12-12 13:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, None] = 'eef329e83923'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'staff_users',
        sa.Column(
            'roles',
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
    )
    op.create_table(
        'staff_sessions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('sub', sa.String(length=255), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('roles', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('user_agent', sa.String(length=400), nullable=True),
        sa.Column('ip', sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_staff_sessions_token_hash',
        'staff_sessions',
        ['token_hash'],
        unique=True,
    )
    op.create_index('ix_staff_sessions_sub', 'staff_sessions', ['sub'], unique=False)
    op.create_index(
        'ix_staff_sessions_expires_at',
        'staff_sessions',
        ['expires_at'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_staff_sessions_expires_at', table_name='staff_sessions')
    op.drop_index('ix_staff_sessions_sub', table_name='staff_sessions')
    op.drop_index('ix_staff_sessions_token_hash', table_name='staff_sessions')
    op.drop_table('staff_sessions')
    op.drop_column('staff_users', 'roles')
