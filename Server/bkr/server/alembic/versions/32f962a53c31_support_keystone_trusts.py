# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""store a Keystone trust id instead of the user's raw login credentials

Revision ID: 32f962a53c31
Revises: 3a141cda8089
Create Date: 2016-09-12 01:35:51.588516

"""

# revision identifiers, used by Alembic.
revision = "32f962a53c31"
down_revision = "3a141cda8089"

from alembic import op
from sqlalchemy import Column, Unicode


def upgrade():
    op.add_column("tg_user", Column("openstack_trust_id", Unicode(length=4000), nullable=True))
    op.drop_column("tg_user", "openstack_tenant_name")
    op.drop_column("tg_user", "openstack_password")
    op.drop_column("tg_user", "openstack_username")


def downgrade():
    op.drop_column("tg_user", "openstack_trust_id")
    op.add_column("tg_user", Column("openstack_username", Unicode(length=255), nullable=True))
    op.add_column("tg_user", Column("openstack_password", Unicode(length=2048), nullable=True))
    op.add_column("tg_user", Column("openstack_tenant_name", Unicode(length=2048), nullable=True))
