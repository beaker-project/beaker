# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Make user_group.is_owner non-NULLable

Revision ID: 23c1263e8988
Revises: 38c273108088
Create Date: 2014-10-09 14:48:13.114158

"""

# revision identifiers, used by Alembic.
revision = "23c1263e8988"
down_revision = "38c273108088"

import sqlalchemy as sa
from alembic import op


def upgrade():
    op.alter_column("user_group", "is_owner", existing_type=sa.Boolean, nullable=False)


def downgrade():
    pass  # no downgrade because we are fixing an upgrade
