"""Migration 009: Widen menu_items image URL columns to Text for long CDN/external URLs.

Revision ID: 009_menu_image_urls_text
Revises: 008_stored_assets
Create Date: 2026-12-04 18:30:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '009_menu_image_urls_text'
down_revision: Union[str, None] = '008_stored_assets'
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

    if inspector is not None and 'menu_items' in tables and bind.dialect.name == 'postgresql':
        cols = {c['name']: c for c in inspector.get_columns('menu_items')}
        for col_name in ('image_url', 'manual_image_url'):
            col_info = cols.get(col_name)
            if col_info is not None and not isinstance(col_info.get('type'), sa.Text):
                op.alter_column(
                    'menu_items',
                    col_name,
                    existing_type=sa.String(length=500),
                    type_=sa.Text(),
                    existing_nullable=True,
                )


def downgrade() -> None:
    bind = op.get_bind()
    try:
        inspector = sa.inspect(bind)
        tables = set(inspector.get_table_names())
    except Exception:
        inspector = None
        tables = set()

    if inspector is not None and 'menu_items' in tables and bind.dialect.name == 'postgresql':
        for col_name in ('image_url', 'manual_image_url'):
            op.alter_column(
                'menu_items',
                col_name,
                existing_type=sa.Text(),
                type_=sa.String(length=500),
                existing_nullable=True,
            )
