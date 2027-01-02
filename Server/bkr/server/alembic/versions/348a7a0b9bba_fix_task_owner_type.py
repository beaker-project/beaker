# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Fix task.owner type

Revision ID: 348a7a0b9bba
Revises: 4ef4b79523e8
Create Date: 2014-10-10 14:35:12.290370

"""

# revision identifiers, used by Alembic.
revision = "348a7a0b9bba"
down_revision = "4ef4b79523e8"

import sqlalchemy as sa
from alembic import op


def upgrade():
    op.alter_column("task", "owner", type_=sa.Unicode(255))


def downgrade():
    pass  # no downgrade because we are fixing a mistake in an upgrade
