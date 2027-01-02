# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Make distro_tree_activity.distro_tree_id non-NULLable

Revision ID: 286ed23a5c1b
Revises: 47ea09370b46
Create Date: 2017-12-20 15:45:45.359156
"""

# revision identifiers, used by Alembic.
revision = "286ed23a5c1b"
down_revision = "47ea09370b46"

from alembic import op
from sqlalchemy import Integer


def upgrade():
    op.alter_column("distro_tree_activity", "distro_tree_id", existing_type=Integer, nullable=False)


def downgrade():
    op.alter_column("distro_tree_activity", "distro_tree_id", existing_type=Integer, nullable=True)
