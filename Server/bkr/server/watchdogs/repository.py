# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence

from sqlalchemy import ColumnElement, Select
from sqlalchemy.orm import contains_eager, with_polymorphic
from sqlalchemy.sql import not_, select

from bkr.common.helpers import utcnow
from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import (
    Job,
    LabController,
    Recipe,
    RecipeResource,
    RecipeSet,
    RecipeTask,
    VirtResource,
    Watchdog,
)

_Resource = with_polymorphic(RecipeResource, [VirtResource])
_COLUMNS = {
    "id": Watchdog.id,
    "job_id": RecipeSet.job_id,
    "recipe_id": Recipe.id,
    "system": _Resource.fqdn,
    "lab_controller": LabController.fqdn,
    "task": RecipeTask.name,
    "kill_time": Watchdog.kill_time,
}


class WatchdogRepository(Repository[Watchdog]):
    """Loads watchdogs, which are active or expired together with their recipe set.

    A watchdog is active as long as any recipe in the recipe set has time left. A host
    recipe can finish before its guests, and its console log is still needed.
    """

    model = Watchdog

    def list(self, query: ListQuery) -> Page[Watchdog]:
        """Return one page of active watchdogs, sorted by job and recipe."""
        statement = (
            self._select(None)
            .where(self._recipe_set_is_active())
            .outerjoin(RecipeSet.lab_controller)
            .outerjoin(Recipe.resource.of_type(_Resource))
            .outerjoin(Watchdog.recipetask)
            .options(
                contains_eager(Watchdog.recipe).options(
                    contains_eager(Recipe.recipeset).contains_eager(RecipeSet.lab_controller),
                    contains_eager(Recipe.resource.of_type(_Resource)),
                ),
                contains_eager(Watchdog.recipetask),
            )
        )
        return paginate(
            self.session,
            statement,
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[RecipeSet.job_id, Recipe.id, Watchdog.id],
        )

    def list_active(self, lab_controller: LabController | None = None) -> Sequence[Watchdog]:
        """Return the active watchdogs, of one lab controller or of all."""
        statement = self._select(lab_controller).where(self._recipe_set_is_active())
        return self.session.scalars(statement).all()

    def list_expired(self, lab_controller: LabController | None = None) -> Sequence[Watchdog]:
        """Return the expired watchdogs, without the jobs which wait for a status update."""
        statement = (
            self._select(lab_controller)
            .join(RecipeSet.job)
            .where(not_(Job.is_dirty), not_(self._recipe_set_is_active()))
        )
        return self.session.scalars(statement).all()

    @staticmethod
    def _select(lab_controller: LabController | None) -> Select[tuple[Watchdog]]:
        statement = (
            select(Watchdog)
            .join(Watchdog.recipe)
            .join(Recipe.recipeset)
            .where(Watchdog.kill_time.is_not(None))
        )
        if lab_controller is not None:
            statement = statement.where(RecipeSet.lab_controller == lab_controller)
        return statement

    @staticmethod
    def _recipe_set_is_active() -> ColumnElement[bool]:
        return (
            select(Watchdog.id)
            .join(Watchdog.recipe)
            .where(Watchdog.kill_time > utcnow())
            .where(Recipe.recipe_set_id == RecipeSet.id)
            .correlate(RecipeSet)
            .exists()
        )
