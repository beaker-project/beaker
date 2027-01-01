# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""
Make power_type.name unique

Revision ID: 8c41e7a5d2f0
Revises: 5d2f7c91be04
Create Date: 2027-01-01 18:00:00.000000
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "8c41e7a5d2f0"
down_revision = "5d2f7c91be04"


def upgrade():
    op.execute(
        "UPDATE power "
        "JOIN power_type ON power_type.id = power.power_type_id "
        "JOIN (SELECT name, MIN(id) AS id FROM power_type GROUP BY name) AS oldest "
        "ON oldest.name = power_type.name "
        "SET power.power_type_id = oldest.id "
        "WHERE power.power_type_id != oldest.id"
    )
    op.execute(
        "DELETE duplicate FROM power_type AS duplicate "
        "JOIN power_type AS older ON older.name = duplicate.name AND older.id < duplicate.id"
    )
    op.create_unique_constraint("name", "power_type", ["name"])


def downgrade():
    op.drop_constraint("name", "power_type", type_="unique")
