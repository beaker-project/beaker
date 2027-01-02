# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Make system.release_action not NULLable

Revision ID: 0f57781e6548
Revises: 5612881c761b
Create Date: 2014-10-01 17:47:12.417236

"""

# revision identifiers, used by Alembic.
revision = "0f57781e6548"
down_revision = "5612881c761b"

import sqlalchemy as sa
from alembic import op


def upgrade():
    op.execute("UPDATE system SET release_action = 'PowerOff' WHERE release_action IS NULL")
    op.alter_column(
        "system",
        "release_action",
        existing_type=sa.Enum("PowerOff", "LeaveOn", "ReProvision"),
        nullable=False,
    )


def downgrade():
    op.alter_column(
        "system",
        "release_action",
        existing_type=sa.Enum("PowerOff", "LeaveOn", "ReProvision"),
        nullable=True,
    )
