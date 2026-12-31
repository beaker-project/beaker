# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""
Replace retention_tag.default_ with the default_retention_tag table

Revision ID: 5d2f7c91be04
Revises: c789086a4ba8
Create Date: 2026-12-31 21:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "5d2f7c91be04"
down_revision = "c789086a4ba8"


def upgrade():
    op.create_table(
        "default_retention_tag",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column(
            "retention_tag_id", sa.Integer, sa.ForeignKey("retention_tag.id"), nullable=False
        ),
        mysql_engine="InnoDB",
    )
    op.execute(
        "INSERT INTO default_retention_tag (id, retention_tag_id) "
        "SELECT 1, id FROM retention_tag WHERE default_ = 1 ORDER BY id LIMIT 1"
    )
    op.drop_column("retention_tag", "default_")


def downgrade():
    op.add_column("retention_tag", sa.Column("default_", sa.Boolean, nullable=True))
    op.execute(
        "UPDATE retention_tag SET default_ = "
        "(id IN (SELECT retention_tag_id FROM default_retention_tag))"
    )
    op.drop_table("default_retention_tag")
