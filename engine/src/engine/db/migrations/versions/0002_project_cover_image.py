"""Añade la ruta de la imagen de portada local del proyecto.

Revision ID: 0002_project_cover_image
Revises: 0001_initial_schema
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_project_cover_image"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("cover_image_path", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("projects", "cover_image_path")
