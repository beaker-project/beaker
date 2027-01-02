# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Conditional recipe reservations

Revision ID: 3a141cda8089
Revises: 468779d8e8
Create Date: 2016-10-12 16:05:55.939714
"""

# revision identifiers, used by Alembic.
revision = "3a141cda8089"
down_revision = "468779d8e8"

from alembic import op
from sqlalchemy import Column, Enum


def upgrade():
    when_enum_type = Enum("always", "onwarn", "onfail", "onabort")
    # Once with server_default to populate existing rows...
    op.add_column(
        "recipe_reservation",
        Column("when", when_enum_type, nullable=False, server_default="always"),
    )
    # Then take the server_default back out, to match the model definition.
    op.alter_column("recipe_reservation", "when", existing_type=when_enum_type, server_default=None)


def downgrade():
    op.drop_column("recipe_reservation", "when")
