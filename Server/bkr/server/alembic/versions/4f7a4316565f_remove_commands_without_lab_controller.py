# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""remove commands without lab controller

Revision ID: 4f7a4316565f
Revises: 1626ad29c170
Create Date: 2016-10-20 11:41:51.353958

"""

# revision identifiers, used by Alembic.
revision = "4f7a4316565f"
down_revision = "1626ad29c170"

from alembic import op


def upgrade():
    op.execute("""
    update command_queue
    set status = 'Aborted'
    where status in ('Queued', 'Running') and
    system_id in (select id from system where lab_controller_id is null)
    """)


def downgrade():
    pass
