# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy import Select
from sqlalchemy.orm import contains_eager, selectin_polymorphic, selectinload
from sqlalchemy.sql import select

from bkr.server.core.paging import SortableColumn, paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import (
    Activity,
    Arch,
    Distro,
    DistroActivity,
    DistroTree,
    DistroTreeActivity,
    Group,
    GroupActivity,
    Job,
    JobActivity,
    LabController,
    LabControllerActivity,
    Recipe,
    RecipeActivity,
    RecipeSet,
    RecipeSetActivity,
    System,
    SystemActivity,
    SystemPool,
    SystemPoolActivity,
    User,
    UserActivity,
)

_COLUMNS = {
    "id": Activity.id,
    "type": Activity.type,
    "service": Activity.service,
    "created": Activity.created,
    "field_name": Activity.field_name,
    "action": Activity.action,
    "old_value": Activity.old_value,
    "new_value": Activity.new_value,
}
_TYPES = [
    DistroActivity,
    DistroTreeActivity,
    GroupActivity,
    JobActivity,
    LabControllerActivity,
    RecipeActivity,
    RecipeSetActivity,
    SystemActivity,
    SystemPoolActivity,
    UserActivity,
]


class ActivityRepository(Repository[Activity]):
    model = Activity

    def list(self, query: ListQuery) -> Page[Activity]:
        """Return one page of all activity, newest first."""
        distro_tree = selectinload(DistroTreeActivity.object)
        return paginate(
            self.session,
            select(Activity).options(
                selectinload(Activity.user),
                selectin_polymorphic(Activity, _TYPES),
                selectinload(DistroActivity.object).load_only(Distro.name),
                distro_tree.load_only(DistroTree.variant),
                distro_tree.joinedload(DistroTree.distro).load_only(Distro.name),
                distro_tree.joinedload(DistroTree.arch),
                selectinload(GroupActivity.object),
                selectinload(JobActivity.object).load_only(Job.id),
                selectinload(LabControllerActivity.object).load_only(LabController.fqdn),
                selectinload(RecipeActivity.object)
                .load_only(Recipe.whiteboard)
                .joinedload(Recipe.recipeset)
                .load_only(RecipeSet.id),
                selectinload(RecipeSetActivity.object)
                .load_only(RecipeSet.id)
                .joinedload(RecipeSet.job)
                .load_only(Job.id),
                selectinload(SystemActivity.object).load_only(System.fqdn),
                selectinload(SystemPoolActivity.object).load_only(SystemPool.name),
                selectinload(UserActivity.object),
            ),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[Activity.id.desc()],
        )

    def _list_type[Entry: Activity](
        self,
        model: type[Entry],
        statement: Select[tuple[Entry]],
        columns: dict[str, SortableColumn],
        query: ListQuery,
        ignored_index: str | None = None,
    ) -> Page[Entry]:
        searches_object = any(name in query.q for name in columns)
        if ignored_index is not None and not searches_object:
            # without it MySQL reads the other table first and sorts all rows
            statement = statement.with_hint(
                model.__table__, "IGNORE INDEX (%s)" % ignored_index, "mysql"
            )
        return paginate(
            self.session,
            statement.options(selectinload(model.user)),
            {**_COLUMNS, **columns},
            query,
            lambda row: row[0],
            default_order=[model.id.desc()],
            count_table=model.__table__,
        )

    def list_distros(self, query: ListQuery) -> Page[DistroActivity]:
        """Return one page of distro activity, newest first."""
        return self._list_type(
            DistroActivity,
            select(DistroActivity)
            .join(DistroActivity.object)
            .options(contains_eager(DistroActivity.object)),
            {"distro": Distro.name, "distro.name": Distro.name},
            query,
            ignored_index="ix_distro_activity_distro_id",
        )

    def list_distro_trees(self, query: ListQuery) -> Page[DistroTreeActivity]:
        """Return one page of distro tree activity, newest first."""
        distro_tree = contains_eager(DistroTreeActivity.object)
        return self._list_type(
            DistroTreeActivity,
            select(DistroTreeActivity)
            .join(DistroTreeActivity.object)
            .join(DistroTree.distro)
            .join(DistroTree.arch)
            .options(
                distro_tree.contains_eager(DistroTree.distro),
                distro_tree.contains_eager(DistroTree.arch),
            ),
            {
                "distro_tree.distro": Distro.name,
                "distro_tree.distro.name": Distro.name,
                "distro_tree.variant": DistroTree.variant,
                "distro_tree.arch": Arch.arch,
            },
            query,
            ignored_index="ix_distro_tree_activity_distro_tree_id",
        )

    def list_groups(self, query: ListQuery) -> Page[GroupActivity]:
        """Return one page of group activity, newest first."""
        return self._list_type(
            GroupActivity,
            select(GroupActivity)
            .join(GroupActivity.object)
            .options(contains_eager(GroupActivity.object)),
            {"group": Group.group_name, "group.group_name": Group.group_name},
            query,
            ignored_index="ix_group_activity_group_id",
        )

    def list_lab_controllers(self, query: ListQuery) -> Page[LabControllerActivity]:
        """Return one page of lab controller activity, newest first."""
        return self._list_type(
            LabControllerActivity,
            select(LabControllerActivity)
            .join(LabControllerActivity.object)
            .options(contains_eager(LabControllerActivity.object)),
            {"lab_controller": LabController.fqdn, "lab_controller.fqdn": LabController.fqdn},
            query,
            ignored_index="ix_lab_controller_activity_lab_controller_id",
        )

    def list_systems(self, query: ListQuery) -> Page[SystemActivity]:
        """Return one page of system activity, newest first."""
        return self._list_type(
            SystemActivity,
            select(SystemActivity)
            .join(SystemActivity.object)
            .options(contains_eager(SystemActivity.object).load_only(System.fqdn)),
            {"system": System.fqdn, "system.fqdn": System.fqdn},
            query,
            ignored_index="ix_system_activity_system_id",
        )

    def list_for_system(self, query: ListQuery, system: System) -> Page[SystemActivity]:
        """Return one page of the activity of one system, newest first."""
        return paginate(
            self.session,
            select(SystemActivity)
            .outerjoin(SystemActivity.user)
            .where(SystemActivity.object == system)
            .options(contains_eager(SystemActivity.user)),
            {
                **_COLUMNS,
                "user": User.user_name,
                "user.user_name": User.user_name,
                "user.email_address": User.email_address,
                "user.display_name": User.display_name,
            },
            query,
            lambda row: row[0],
            default_order=[SystemActivity.id.desc()],
        )

    def list_pools(self, query: ListQuery) -> Page[SystemPoolActivity]:
        """Return one page of system pool activity, newest first."""
        return self._list_type(
            SystemPoolActivity,
            select(SystemPoolActivity)
            .join(SystemPoolActivity.object)
            .outerjoin(SystemPool.owning_user)
            .outerjoin(SystemPool.owning_group)
            .options(contains_eager(SystemPoolActivity.object)),
            {
                "pool": SystemPool.name,
                "pool.name": SystemPool.name,
                "pool.owner.user_name": User.user_name,
                "pool.owner.group_name": Group.group_name,
            },
            query,
        )
