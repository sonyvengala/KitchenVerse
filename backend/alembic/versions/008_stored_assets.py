"""Migration 008: Add stored_assets table for durable uploads and ensure per-kitchen ingredient scoping.

Revision ID: 008_stored_assets
Revises: 007_add_ingredient_unit_cost
Create Date: 2026-12-04 12:00:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '008_stored_assets'
down_revision: Union[str, None] = '007_add_ingredient_unit_cost'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    try:
        inspector = sa.inspect(bind)
        tables = set(inspector.get_table_names())
    except Exception:
        inspector = None
        tables = set()

    if 'stored_assets' not in tables:
        op.create_table(
            'stored_assets',
            sa.Column('id', sa.String(length=36), primary_key=True),
            sa.Column('storage_key', sa.String(length=255), nullable=False, unique=True),
            sa.Column('original_filename', sa.String(length=255), nullable=False),
            sa.Column('mime_type', sa.String(length=100), nullable=False),
            sa.Column('file_size', sa.Integer(), nullable=False),
            sa.Column('file_hash', sa.String(length=64), nullable=True),
            sa.Column('data', sa.LargeBinary(), nullable=False),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index('ix_stored_assets_storage_key', 'stored_assets', ['storage_key'], unique=True)
        op.create_index('ix_stored_assets_file_hash', 'stored_assets', ['file_hash'], unique=False)

    # Ensure ingredients do not retain any accidental global unique constraint on name alone
    if inspector is not None and 'ingredients' in tables and bind.dialect.name == 'postgresql':
        try:
            uniques = inspector.get_unique_constraints('ingredients')
            for uq in uniques:
                cols = uq.get('column_names') or []
                uq_name = uq.get('name')
                if cols == ['name'] and uq_name:
                    op.drop_constraint(uq_name, 'ingredients', type_='unique')
        except Exception:
            pass


def downgrade() -> None:
    bind = op.get_bind()
    try:
        inspector = sa.inspect(bind)
        tables = set(inspector.get_table_names())
    except Exception:
        tables = set()

    if 'stored_assets' in tables:
        op.drop_table('stored_assets')

