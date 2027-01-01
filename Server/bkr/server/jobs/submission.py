# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence
from dataclasses import dataclass

from bkr.server.arches.repository import ArchRepository
from bkr.server.configuration.repository import ConfigItemRepository
from bkr.server.core.errors import InvalidError
from bkr.server.database import AnySession
from bkr.server.installopts import InstallOptionsText
from bkr.server.jobs.schemas import (
    DistroRequest,
    MachineRecipeRequest,
    RecipeRequest,
    RecipeSetRequest,
    ReservationRequest,
    TaskRequest,
)
from bkr.server.model import (
    DistroTree,
    EmailAddress,
    Group,
    GuestRecipe,
    HostRequires,
    Installation,
    Job,
    LabController,
    MachineRecipe,
    Product,
    Recipe,
    RecipeKSAppend,
    RecipeRepo,
    RecipeReservationRequest,
    RecipeSet,
    RecipeTask,
    RecipeTaskParam,
    ReservationDuration,
    RetentionTag,
    System,
    SystemStatus,
    Task,
    TaskPackage,
    User,
)
from bkr.server.needpropertyxml import INVALID_CONDITION_ERRORS, XmlHost
from bkr.server.retention_tags.repository import RetentionTagRepository
from bkr.server.tasks.repository import TaskRepository


@dataclass(frozen=True)
class ReserveOptions:
    """What the user chose for a reserve job."""

    whiteboard: str | None = None
    system: System | None = None
    lab_controller: LabController | None = None
    install_options: InstallOptionsText = InstallOptionsText()
    duration: ReservationDuration = ReservationDuration()


def create_job(
    session: AnySession,
    submitter: User,
    owner: User,
    recipesets: Sequence[RecipeSet],
    retention_tag: RetentionTag | None = None,
    whiteboard: str | None = None,
    group: Group | None = None,
    product: Product | None = None,
    cc: Sequence[EmailAddress] = (),
    extra_xml: str | None = None,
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
        cc=cc,
        extra_xml=extra_xml,
    )


def create_recipeset(
    session: AnySession, request: RecipeSetRequest, ignore_missing_tasks: bool = False
) -> RecipeSet:
    """Return a new recipe set, or raise if a distro or a task is unknown."""
    return RecipeSet(
        [
            _create_machine_recipe(session, recipe, ignore_missing_tasks)
            for recipe in request.recipes
        ],
        priority=request.priority,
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
                [_create_reserve_recipe(session, user, distro_tree, options)],
                lab_controller=options.lab_controller,
            )
            for distro_tree in distro_trees
        ],
        whiteboard=options.whiteboard or _get_reserve_whiteboard(distro_trees, options),
    )


def create_inventory_job(
    session: AnySession,
    user: User,
    system: System,
) -> Job:
    """Return a new job which scans the hardware of the system with the most suitable distro."""
    distro_tree = system.distro_tree_for_inventory()
    if distro_tree is None:
        raise InvalidError(
            "Could not find a compatible distro for hardware scanning available to this system"
        )
    _require_reservable(system, user)
    whiteboard = "Update Inventory for %s" % system.fqdn
    recipe = MachineRecipe.for_distro_tree(
        distro_tree,
        tasks=[
            RecipeTask.from_task(_get_task(session, "/distribution/check-install")),
            RecipeTask.from_task(_get_task(session, "/distribution/inventory")),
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


def _create_machine_recipe(
    session: AnySession, request: MachineRecipeRequest, ignore_missing_tasks: bool
) -> MachineRecipe:
    recipe = _create_recipe(session, MachineRecipe, request, ignore_missing_tasks)
    for guest_request in request.guests:
        guest = _create_recipe(session, GuestRecipe, guest_request, ignore_missing_tasks)
        guest.set_guest(guest_request.guestname, guest_request.guestargs)
        recipe.add_guest(guest)
    return recipe


def _create_recipe[AnyRecipe: Recipe](
    session: AnySession,
    recipe_class: type[AnyRecipe],
    request: RecipeRequest,
    ignore_missing_tasks: bool,
) -> AnyRecipe:
    host_requires = HostRequires(request.host_requires)
    _require_valid_conditions(host_requires)
    if isinstance(request.distro, str):
        distro_tree = _find_distro_tree(request.distro)
        distro_requires = request.distro
        installation = distro_tree.create_installation_from_tree()
    else:
        distro_tree = distro_requires = None
        installation = _create_installation(session, request.distro)
    recipe = recipe_class(
        distro_tree=distro_tree,
        distro_requires=distro_requires,
        installation=installation,
        host_requires=host_requires,
        install_options=InstallOptionsText(
            request.ks_meta, request.kernel_options, request.kernel_options_post
        ),
        partitions=request.partitions,
        whiteboard=request.whiteboard,
        role=request.role,
        kickstart=request.kickstart,
        ks_appends=[RecipeKSAppend(ks_append=ks_append) for ks_append in request.ks_appends],
        autopick_random=request.autopick_random,
        panic=request.panic,
        reservation_request=_create_reservation_request(request.reservation),
        custom_packages=_get_packages(request.packages),
        repos=[RecipeRepo(name=repo.name, url=repo.url) for repo in request.repos],
    )
    for task in _create_tasks(session, request.tasks, ignore_missing_tasks):
        recipe.add_task(task)
    return recipe


def _require_valid_conditions(host_requires: HostRequires) -> None:
    try:
        XmlHost.from_string(host_requires.xml).apply_filter(System.query)
    except INVALID_CONDITION_ERRORS as error:
        raise InvalidError("Error in hostRequires: %s" % error)


def _find_distro_tree(distro_requires: str) -> DistroTree:
    try:
        query = DistroTree.by_filter(distro_requires)
    except INVALID_CONDITION_ERRORS as error:
        raise InvalidError("Error in distroRequires: %s" % error)
    distro_tree = query.first()
    if distro_tree is None:
        raise InvalidError("No distro tree matches Recipe: %s" % distro_requires)
    return distro_tree


def _create_installation(session: AnySession, request: DistroRequest) -> Installation:
    arch = ArchRepository(session).get_by_name(request.arch)
    if arch is None:
        raise InvalidError("No arch matches: %s" % request.arch)
    return Installation(
        tree_url=request.tree_url,
        initrd_path=request.initrd_path,
        kernel_path=request.kernel_path,
        image_path=request.image_path,
        arch=arch,
        distro_name=request.name,
        osmajor=request.osmajor,
        osminor=request.osminor,
        variant=request.variant,
    )


def _create_reservation_request(
    request: ReservationRequest | None,
) -> RecipeReservationRequest | None:
    if request is None:
        return None
    return RecipeReservationRequest(
        ReservationDuration.from_seconds(request.duration), request.when
    )


def _get_packages(names: Sequence[str]) -> list[TaskPackage]:
    return list(dict.fromkeys(TaskPackage.lazy_create(package=name) for name in names))


def _get_task(session: AnySession, name: str) -> Task:
    task = TaskRepository(session).get_by_name(name)
    if task is None:
        raise InvalidError("No such task: %s" % name)
    return task


def _create_tasks(
    session: AnySession, requests: Sequence[TaskRequest], ignore_missing_tasks: bool
) -> list[RecipeTask]:
    tasks = []
    missing = []
    for request in requests:
        params = [RecipeTaskParam(name=param.name, value=param.value) for param in request.params]
        if request.fetch_url is not None:
            tasks.append(
                RecipeTask.from_fetch_url(
                    request.fetch_url,
                    subdir=request.fetch_subdir,
                    name=request.name,
                    params=params,
                    role=request.role,
                )
            )
            continue
        name = request.name or ""
        task = TaskRepository(session).get_by_name(name)
        if task is None or not task.valid:
            missing.append(name)
        else:
            tasks.append(RecipeTask.from_task(task, params, request.role))
    if missing and not ignore_missing_tasks:
        raise InvalidError("Invalid task(s): %s" % ", ".join(missing))
    return tasks


def _get_reserve_whiteboard(distro_trees: Sequence[DistroTree], options: ReserveOptions) -> str:
    if options.system is not None:
        system_choice = "a specific system"
    elif options.lab_controller is not None:
        system_choice = "any lab system"
    else:
        system_choice = "any system"
    names = dict.fromkeys(distro_tree.distro.name for distro_tree in distro_trees)
    return "Reserve Workflow provision of distro %s on %s for %d seconds" % (
        ", ".join(names),
        system_choice,
        options.duration.seconds,
    )


def _create_reserve_recipe(
    session: AnySession, user: User, distro_tree: DistroTree, options: ReserveOptions
) -> MachineRecipe:
    if options.system is not None:
        _require_reservable(options.system, user)
        _require_compatible(options.system, distro_tree)
    else:
        _require_candidate_systems(user, distro_tree, options.lab_controller)
    params = [RecipeTaskParam("RESERVETIME", str(options.duration.seconds))]
    recipe = MachineRecipe.for_distro_tree(
        distro_tree,
        tasks=[
            RecipeTask.from_task(_get_task(session, "/distribution/check-install")),
            RecipeTask.from_task(_get_task(session, "/distribution/reservesys"), params),
        ],
        panic="ignore",
        install_options=options.install_options,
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
