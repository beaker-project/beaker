# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence
from dataclasses import dataclass

from bkr.server.configuration.repository import ConfigItemRepository
from bkr.server.core.errors import InvalidError
from bkr.server.database import AnySession
from bkr.server.model import (
    DistroTree,
    Group,
    Job,
    LabController,
    MachineRecipe,
    Product,
    RecipeSet,
    RecipeTask,
    RecipeTaskParam,
    RetentionTag,
    System,
    SystemStatus,
    Task,
    User,
)
from bkr.server.retention_tags.repository import RetentionTagRepository


@dataclass(frozen=True)
class ReserveOptions:
    """What the user chose for a reserve job."""

    whiteboard: str | None = None
    system: System | None = None
    lab_controller: LabController | None = None
    ks_meta: str | None = None
    kernel_options: str | None = None
    kernel_options_post: str | None = None
    reserve_seconds: int | None = None


def create_job(
    session: AnySession,
    submitter: User,
    owner: User,
    recipesets: Sequence[RecipeSet],
    retention_tag: RetentionTag | None = None,
    whiteboard: str | None = None,
    group: Group | None = None,
    product: Product | None = None,
) -> Job:
    """Return a new job, or raise if the submitter may not submit it."""
    validity_days = ConfigItemRepository(session).get_root_password_validity()
    if submitter.is_root_password_expired(validity_days):
        raise InvalidError(
            "Your root password has expired, please change or clear it in order to submit jobs."
        )
    if submitter != owner and not submitter.is_delegate_for(owner):
        raise InvalidError("%s is not a valid submission delegate for %s" % (submitter, owner))
    if group is not None and group not in owner.groups:
        raise InvalidError("User %s is not a member of group %s" % (owner, group))
    for recipeset in recipesets:
        recipeset.limit_priority(owner)
    return Job(
        submitter=submitter,
        owner=owner,
        recipesets=recipesets,
        retention_tag=retention_tag or _get_default_retention_tag(session),
        whiteboard=whiteboard,
        group=group,
        product=product,
    )


def create_reserve_job(
    session: AnySession,
    user: User,
    distro_trees: Sequence[DistroTree],
    options: ReserveOptions,
) -> Job:
    """Return a new job which reserves one system for each distro tree."""
    return create_job(
        session,
        submitter=user,
        owner=user,
        recipesets=[
            RecipeSet(
                [_create_reserve_recipe(user, distro_tree, options)],
                lab_controller=options.lab_controller,
            )
            for distro_tree in distro_trees
        ],
        whiteboard=options.whiteboard,
    )


def create_inventory_job(
    session: AnySession,
    user: User,
    system: System,
    distro_tree: DistroTree,
    whiteboard: str | None = None,
) -> Job:
    """Return a new job which scans the hardware of the system."""
    _require_reservable(system, user)
    recipe = MachineRecipe.for_distro_tree(
        distro_tree,
        tasks=[
            RecipeTask.from_task(Task.by_name("/distribution/check-install")),
            RecipeTask.from_task(Task.by_name("/distribution/inventory")),
        ],
        whiteboard=whiteboard,
    )
    recipe.force_system(system)
    return create_job(
        session,
        submitter=user,
        owner=user,
        recipesets=[RecipeSet([recipe])],
        whiteboard=whiteboard,
    )


def _get_default_retention_tag(session: AnySession) -> RetentionTag:
    retention_tag = RetentionTagRepository(session).get_default()
    if retention_tag is None:
        raise InvalidError("There is no default retention tag")
    return retention_tag


def _create_reserve_recipe(
    user: User, distro_tree: DistroTree, options: ReserveOptions
) -> MachineRecipe:
    if options.system is not None:
        _require_reservable(options.system, user)
        _require_compatible(options.system, distro_tree)
    else:
        _require_candidate_systems(user, distro_tree, options.lab_controller)
    params = [RecipeTaskParam("RESERVETIME", str(options.reserve_seconds))]
    recipe = MachineRecipe.for_distro_tree(
        distro_tree,
        tasks=[
            RecipeTask.from_task(Task.by_name("/distribution/check-install")),
            RecipeTask.from_task(Task.by_name("/distribution/reservesys"), params),
        ],
        panic="ignore",
        ks_meta=options.ks_meta,
        kernel_options=options.kernel_options,
        kernel_options_post=options.kernel_options_post,
    )
    if options.system is not None:
        recipe.force_system(options.system)
    elif options.lab_controller is not None:
        recipe.require_lab_controller(options.lab_controller)
    return recipe


def _require_reservable(system: System, user: User) -> None:
    if system.status == SystemStatus.removed:
        raise InvalidError("%s is removed" % system)
    if not system.can_reserve(user):
        raise InvalidError("You do not have access to reserve %s" % system)


def _require_compatible(system: System, distro_tree: DistroTree) -> None:
    if not system.in_lab_with_distro_tree(distro_tree):
        raise InvalidError("%s is not available on %s" % (distro_tree, system.lab_controller))
    if not system.compatible_with_distro_tree(
        arch=distro_tree.arch,
        osmajor=distro_tree.distro.osversion.osmajor.osmajor,
        osminor=distro_tree.distro.osversion.osminor,
    ):
        raise InvalidError("%s does not support %s" % (system, distro_tree))


def _require_candidate_systems(
    user: User, distro_tree: DistroTree, lab_controller: LabController | None
) -> None:
    if lab_controller is not None and not distro_tree.url_in_lab(lab_controller):
        raise InvalidError("%s is not available on %s" % (distro_tree, lab_controller))
    candidates = MachineRecipe.hypothetical_candidate_systems(
        user, distro_tree=distro_tree, lab_controller=lab_controller
    )
    if not candidates.count():
        message = "No available systems compatible with %s" % distro_tree
        if lab_controller is not None:
            message += " on %s" % lab_controller
        raise InvalidError(message)
