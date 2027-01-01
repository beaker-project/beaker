# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import Arch, OSMajor, Task, TaskType

_COLUMNS = {
    "id": Task.id,
    "name": Task.name,
    "description": Task.description,
    "version": Task.version,
}
_RELATED_COLUMNS = {
    "type": (Task.types, TaskType.type),
    "excluded_arch": (Task.excluded_arches, Arch.arch),
    "excluded_osmajor": (Task.excluded_osmajors, OSMajor.osmajor),
}


class TaskRepository(Repository[Task]):
    model = Task

    def get_by_name(self, name: str) -> Task | None:
        """Return the task with the given name, or None."""
        return self.session.scalars(select(Task).where(Task.name == name)).one_or_none()

    def list_valid(self, query: ListQuery) -> Page[Task]:
        """Return one page of the tasks which are not disabled, sorted by their name."""
        return paginate(
            self.session,
            select(Task).where(Task.valid.is_(True)),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[Task.name],
            related_columns=_RELATED_COLUMNS,
            partial_columns=[Task.name],
        )
