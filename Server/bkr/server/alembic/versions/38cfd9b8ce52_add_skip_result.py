# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""add Skip result

Revision ID: 38cfd9b8ce52
Revises: 2e171e6198e6
Create Date: 2016-07-05 12:56:44.933243
"""

# revision identifiers, used by Alembic.
revision = "38cfd9b8ce52"
down_revision = "2e171e6198e6"


from bkr.server.alembic.migration_utils import add_enum_value, drop_enum_value


def upgrade():
    add_enum_value("job", "result", "Skip", nullable=False)
    add_enum_value("recipe_set", "result", "Skip", nullable=False)
    add_enum_value("recipe", "result", "Skip", nullable=False)
    add_enum_value("recipe_task", "result", "Skip", nullable=False)
    add_enum_value("recipe_task_result", "result", "Skip", nullable=False)


def downgrade():
    drop_enum_value("job", "result", "Skip", nullable=False)
    drop_enum_value("recipe_set", "result", "Skip", nullable=False)
    drop_enum_value("recipe", "result", "Skip", nullable=False)
    drop_enum_value("recipe_task", "result", "Skip", nullable=False)
    drop_enum_value("recipe_task_result", "result", "Skip", nullable=False)
