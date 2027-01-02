# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Expand system.status_reason

Revision ID: 5612881c761b
Revises: 42c18b6580e0
Create Date: 2014-10-01 17:43:47.862690

"""

# revision identifiers, used by Alembic.
revision = "5612881c761b"
down_revision = "42c18b6580e0"

import sqlalchemy as sa
from alembic import op


def upgrade():
    op.alter_column("system", "status_reason", type_=sa.Unicode(4000), nullable=True)


def downgrade():
    op.alter_column("system", "status_reason", type_=sa.Unicode(255), nullable=True)
