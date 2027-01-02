# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""Fix task status NULLability

Revision ID: 19b9071910f9
Revises: 431e4e2ccbba
Create Date: 2014-10-07 14:56:14.828618

"""

# revision identifiers, used by Alembic.
revision = "19b9071910f9"
down_revision = "431e4e2ccbba"

import sqlalchemy as sa
from alembic import op


def upgrade():
    op.alter_column(
        "job",
        "status",
        existing_type=sa.Enum(
            "New",
            "Processed",
            "Queued",
            "Scheduled",
            "Waiting",
            "Running",
            "Completed",
            "Cancelled",
            "Aborted",
            "Reserved",
        ),
        nullable=False,
    )
    op.alter_column(
        "recipe_set",
        "status",
        existing_type=sa.Enum(
            "New",
            "Processed",
            "Queued",
            "Scheduled",
            "Waiting",
            "Running",
            "Completed",
            "Cancelled",
            "Aborted",
            "Reserved",
        ),
        nullable=False,
    )
    op.alter_column(
        "recipe",
        "status",
        existing_type=sa.Enum(
            "New",
            "Processed",
            "Queued",
            "Scheduled",
            "Waiting",
            "Running",
            "Completed",
            "Cancelled",
            "Aborted",
            "Reserved",
        ),
        nullable=False,
    )
    op.alter_column(
        "recipe_task",
        "status",
        existing_type=sa.Enum(
            "New",
            "Processed",
            "Queued",
            "Scheduled",
            "Waiting",
            "Running",
            "Completed",
            "Cancelled",
            "Aborted",
            "Reserved",
        ),
        nullable=False,
    )


def downgrade():
    pass  # no downgrade because we are fixing a mistake in an upgrade
