# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Remove unused system.deleted column

Revision ID: 59b98f6e0120
Revises: b1a6732734e
Create Date: 2016-01-25 15:28:26.711117
"""

# revision identifiers, used by Alembic.
revision = "59b98f6e0120"
down_revision = "b1a6732734e"

from alembic import op
from sqlalchemy import Boolean, Column


def upgrade():
    op.drop_column("system", "deleted")


def downgrade():
    op.add_column("system", Column("deleted", Boolean, nullable=False, default=False))
    op.alter_column("system", "deleted", existing_type=Boolean, nullable=True)
