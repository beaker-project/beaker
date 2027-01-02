# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Make system.fqdn unique

Revision ID: 23cbe32ac74e
Revises: 0f57781e6548
Create Date: 2014-10-02 16:12:05.951034

"""

# revision identifiers, used by Alembic.
revision = "23cbe32ac74e"
down_revision = "0f57781e6548"

from alembic import op


def upgrade():
    op.create_unique_constraint("fqdn", "system", ["fqdn"])


def downgrade():
    op.drop_constraint("fqdn", "system", type_="unique")
