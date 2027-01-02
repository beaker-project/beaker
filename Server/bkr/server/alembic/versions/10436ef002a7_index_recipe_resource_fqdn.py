# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""index recipe_resource.fqdn

Revision ID: 10436ef002a7
Revises: 53942581687f
Create Date: 2015-01-27 10:51:51.552217

"""

# revision identifiers, used by Alembic.
revision = "10436ef002a7"
down_revision = "53942581687f"

from alembic import op


def upgrade():
    op.create_index("ix_recipe_resource_fqdn", "recipe_resource", ["fqdn"])


def downgrade():
    op.drop_index("ix_recipe_resource_fqdn", table_name="recipe_resource")
