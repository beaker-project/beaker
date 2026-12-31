# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import DefaultRetentionTag


class DefaultRetentionTagRepository(Repository[DefaultRetentionTag]):
    model = DefaultRetentionTag

    def get_current(self) -> DefaultRetentionTag | None:
        """Return the pointer to the default retention tag, or None."""
        return self.session.scalars(select(DefaultRetentionTag)).one_or_none()
