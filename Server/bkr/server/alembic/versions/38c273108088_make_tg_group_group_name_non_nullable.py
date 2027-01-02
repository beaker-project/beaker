# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Make tg_group.group_name non-NULLable

Revision ID: 38c273108088
Revises: 23cbe32ac74e
Create Date: 2014-10-09 14:40:20.050908

"""

# revision identifiers, used by Alembic.
revision = "38c273108088"
down_revision = "23cbe32ac74e"

import sqlalchemy as sa
from alembic import op


def upgrade():
    op.alter_column("tg_group", "group_name", existing_type=sa.Unicode(255), nullable=False)


def downgrade():
    pass  # no downgrade because we are fixing an upgrade
