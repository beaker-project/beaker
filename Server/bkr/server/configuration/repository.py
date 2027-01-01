# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.errors import NotFoundError
from bkr.server.core.repository import Repository
from bkr.server.model import ConfigItem


class ConfigItemRepository(Repository[ConfigItem]):
    model = ConfigItem

    def get_by_name(self, name: str) -> ConfigItem | None:
        """Return the setting with the given name, or None."""
        return self.session.scalars(select(ConfigItem).where(ConfigItem.name == name)).one_or_none()

    def get_root_password_validity(self) -> int | None:
        """Return the number of days a root password is valid, or None if it never expires."""
        setting = self.get_by_name("root_password_validity")
        if setting is None:
            raise NotFoundError("Setting root_password_validity does not exist")
        validity = setting.current_value()
        return validity if isinstance(validity, int) else None
