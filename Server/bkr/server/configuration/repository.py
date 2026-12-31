# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import ConfigItem


class ConfigItemRepository(Repository[ConfigItem]):
    model = ConfigItem

    def get_by_name(self, name: str) -> ConfigItem | None:
        """Return the setting with the given name, or None."""
        return self.session.scalars(select(ConfigItem).where(ConfigItem.name == name)).one_or_none()
