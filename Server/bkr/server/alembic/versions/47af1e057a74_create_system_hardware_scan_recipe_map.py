# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Create system_hardware_scan_recipe_map

Revision ID: 47af1e057a74
Revises: 19d89d5fbde6
Create Date: 2015-05-12 12:20:58.644650

"""

# revision identifiers, used by Alembic.
revision = "47af1e057a74"
down_revision = "19d89d5fbde6"

import sqlalchemy as sa
from alembic import op


def upgrade():
    op.create_table(
        "system_hardware_scan_recipe_map",
        sa.Column("system_id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["system_id"], ["system.id"], onupdate="CASCADE", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["recipe_id"], ["recipe.id"], onupdate="CASCADE", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("system_id", "recipe_id"),
        mysql_engine="InnoDB",
    )


def downgrade():
    op.drop_table("system_hardware_scan_recipe_map")
