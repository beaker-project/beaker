# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""
add image_path to Installation table

Revision ID: 140c5eea2836
Revises: 4b3a6065eba2
Create Date: 2022-09-01 18:06:05.437563
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "140c5eea2836"
down_revision = "4b3a6065eba2"


def upgrade():
    op.add_column("installation", sa.Column("image_path", sa.UnicodeText(), nullable=True))


def downgrade():
    op.drop_column("installation", "image_path")
