# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Preserve arbitrary XML in Job column

Revision ID: b830bfac525
Revises: 1b4aec9ce90d
Create Date: 2015-11-10 23:41:01.990834

"""

revision = "b830bfac525"
down_revision = "1b4aec9ce90d"

import sqlalchemy as sa
from alembic import op


def upgrade():
    op.add_column("job", sa.Column("extra_xml", sa.UnicodeText(), nullable=True))


def downgrade():
    op.drop_column("job", "extra_xml")
