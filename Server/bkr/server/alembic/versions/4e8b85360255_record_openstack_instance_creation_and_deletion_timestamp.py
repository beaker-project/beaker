# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""record OpenStack instance creation and deletion timestamps

Revision ID: 4e8b85360255
Revises: 32f962a53c31
Create Date: 2016-10-26 13:08:43.952818

"""

# revision identifiers, used by Alembic.
revision = "4e8b85360255"
down_revision = "32f962a53c31"

from alembic import op
from sqlalchemy import Column, DateTime


def upgrade():
    # The existing rows may have NULL in these columns.
    op.add_column("virt_resource", Column("instance_created", DateTime, nullable=True))
    op.add_column("virt_resource", Column("instance_deleted", DateTime, nullable=True))


def downgrade():
    op.drop_column("virt_resource", "instance_created")
    op.drop_column("virt_resource", "instance_deleted")
