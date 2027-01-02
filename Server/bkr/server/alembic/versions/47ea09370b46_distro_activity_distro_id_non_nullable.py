# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Make distro_activity.distro_id non-NULLable

Revision ID: 47ea09370b46
Revises: 404960aab655
Create Date: 2017-12-20 15:18:46.168613
"""

# revision identifiers, used by Alembic.
revision = "47ea09370b46"
down_revision = "404960aab655"

from alembic import op
from sqlalchemy import Integer


def upgrade():
    op.alter_column("distro_activity", "distro_id", existing_type=Integer, nullable=False)


def downgrade():
    op.alter_column("distro_activity", "distro_id", existing_type=Integer, nullable=True)
