# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""support group description

Revision ID: 38d7abc90c54
Revises: 59b98f6e0120
Create Date: 2016-03-04 09:22:27.538702

"""

# revision identifiers, used by Alembic.
revision = "38d7abc90c54"
down_revision = "59b98f6e0120"

import sqlalchemy as sa
from alembic import op


def upgrade():
    op.add_column("tg_group", sa.Column("description", sa.Unicode(length=4000)))


def downgrade():
    op.drop_column("tg_group", "description")
