# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Index recipe.start_time

Revision ID: 2c0f1c0a668b
Revises: 3fc28d7eb6d3
Create Date: 2014-10-10 11:24:56.207992

"""

# revision identifiers, used by Alembic.
revision = "2c0f1c0a668b"
down_revision = "3fc28d7eb6d3"

import sqlalchemy as sa
from alembic import op


def upgrade():
    indexes = sa.inspect(op.get_bind()).get_indexes("recipe")
    if not any(index["column_names"] == ["start_time"] for index in indexes):
        op.create_index("ix_recipe_start_time", "recipe", ["start_time"])


def downgrade():
    indexes = sa.inspect(op.get_bind()).get_indexes("recipe")
    if any(index["name"] == "ix_recipe_start_time" for index in indexes):
        op.drop_index("ix_recipe_start_time", "recipe")
