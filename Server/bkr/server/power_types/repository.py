# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import func, select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import Power, PowerType

_COLUMNS = {"id": PowerType.id, "name": PowerType.name}


class PowerTypeRepository(Repository[PowerType]):
    model = PowerType

    def get_by_name(self, name: str | None) -> PowerType | None:
        """Return the power type with the given name, or None."""
        return self.session.scalars(select(PowerType).where(PowerType.name == name)).one_or_none()

    def list(self, query: ListQuery) -> Page[PowerType]:
        """Return one page of power types."""
        return paginate(
            self.session,
            select(PowerType),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[PowerType.name],
        )

    def count_systems(self, power_type: PowerType) -> int:
        """Return how many systems use the power type."""
        statement = select(func.count(Power.id)).where(Power.power_type == power_type)
        return self.session.scalar(statement) or 0
