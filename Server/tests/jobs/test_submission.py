# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy.exc import OperationalError

from bkr.common.helpers import utcnow
from bkr.server.arches.repository import ArchRepository
from bkr.server.configuration.repository import ConfigItemRepository
from bkr.server.core.errors import InvalidError, NotFoundError
from bkr.server.jobs.schemas import (
    DistroRequest,
    GuestRecipeRequest,
    MachineRecipeRequest,
    RecipeSetRequest,
    ReservationRequest,
    TaskParamRequest,
    TaskRequest,
)
from bkr.server.jobs.submission import (
    ReserveOptions,
    create_job,
    create_recipeset,
    create_reserve_job,
)
from bkr.server.model import (
    Arch,
    ConfigItem,
    Distro,
    DistroTree,
    Group,
    MachineRecipe,
    OSMajor,
    OSVersion,
    RecipeReservationCondition,
    RecipeSet,
    RecipeTask,
    RetentionTag,
    SystemPool,
    Task,
    TaskPackage,
    TaskPriority,
    User,
)
from bkr.server.retention_tags.repository import RetentionTagRepository
from bkr.server.tasks.repository import TaskRepository


@pytest.fixture
def default_tag(monkeypatch: pytest.MonkeyPatch) -> RetentionTag:
    tag = RetentionTag(tag="scratch")
    monkeypatch.setattr(RetentionTagRepository, "get_default", Mock(return_value=tag))
    validity = ConfigItem(name="root_password_validity", numeric=True)
    validity.set_value(30, User(user_name="admin"))
    monkeypatch.setattr(ConfigItemRepository, "get_by_name", Mock(return_value=validity))
    return tag


@pytest.fixture
def expired_user() -> User:
    user = User(user_name="expired")
    user.root_password = "gyfrinachol"
    user.rootpw_changed = utcnow() - timedelta(days=31)
    return user


@pytest.fixture
def recipesets() -> list[RecipeSet]:
    recipe = MachineRecipe()
    recipe.add_task(RecipeTask(name="/distribution/check-install"))
    return [RecipeSet([recipe])]


@pytest.fixture
def delegates(monkeypatch: pytest.MonkeyPatch) -> Mock:
    is_delegate_for = Mock(return_value=True)
    monkeypatch.setattr(User, "is_delegate_for", is_delegate_for)
    return is_delegate_for


def test_create_job_uses_the_default_retention_tag(default_tag, recipesets, delegates):
    submitter = User(user_name="submitter")
    owner = User(user_name="owner")

    job = create_job(Mock(), submitter, owner, recipesets)

    assert (job.submitter, job.owner, job.retention_tag) == (submitter, owner, default_tag)


def test_create_job_keeps_the_given_retention_tag(default_tag, recipesets):
    user = User(user_name="user")
    tag = RetentionTag(tag="audit")

    assert create_job(Mock(), user, user, recipesets, retention_tag=tag).retention_tag is tag


def test_create_job_rejects_a_submitter_with_an_expired_root_password(
    default_tag, recipesets, expired_user
):
    with pytest.raises(InvalidError, match="root password has expired"):
        create_job(Mock(), expired_user, User(user_name="owner"), recipesets)


def test_create_job_needs_the_root_password_validity_setting(
    default_tag, recipesets, expired_user, monkeypatch
):
    monkeypatch.setattr(ConfigItemRepository, "get_by_name", Mock(return_value=None))

    with pytest.raises(NotFoundError, match="root_password_validity does not exist"):
        create_job(Mock(), expired_user, expired_user, recipesets)


def test_create_job_ignores_the_root_password_of_the_owner(
    default_tag, recipesets, expired_user, delegates
):
    job = create_job(Mock(), User(user_name="submitter"), expired_user, recipesets)

    assert job.owner is expired_user


def test_create_job_rejects_a_submitter_who_is_not_a_delegate(default_tag, recipesets, delegates):
    delegates.return_value = False

    with pytest.raises(InvalidError, match="bot is not a valid submission delegate for owner"):
        create_job(Mock(), User(user_name="bot"), User(user_name="owner"), recipesets)


def test_create_job_rejects_a_group_of_which_the_owner_is_not_a_member(
    default_tag, recipesets, monkeypatch
):
    user = User(user_name="user")
    monkeypatch.setattr(User, "groups", [])

    with pytest.raises(InvalidError, match="User user is not a member of group admins"):
        create_job(Mock(), user, user, recipesets, group=Group(group_name="admins"))


@pytest.mark.parametrize(
    ("priority", "expected"),
    [
        (TaskPriority.low, TaskPriority.low),
        (TaskPriority.normal, TaskPriority.normal),
        (TaskPriority.urgent, TaskPriority.normal),
    ],
)
def test_create_job_limits_the_priority(default_tag, recipesets, monkeypatch, priority, expected):
    user = User(user_name="user")
    monkeypatch.setattr(User, "is_admin", Mock(return_value=False))
    monkeypatch.setattr(User, "has_permission", Mock(return_value=False))

    job = create_job(Mock(), user, user, [RecipeSet(recipesets[0].recipes, priority=priority)])

    assert job.recipesets[0].priority == expected


@pytest.fixture
def arch(monkeypatch: pytest.MonkeyPatch) -> Arch:
    arch = Arch(arch="x86_64")
    monkeypatch.setattr(
        ArchRepository, "get_by_name", lambda self, name: arch if name == "x86_64" else None
    )
    return arch


@pytest.fixture
def recipe_request() -> MachineRecipeRequest:
    return MachineRecipeRequest(
        distro=DistroRequest(
            tree_url="http://example.com/os/",
            initrd_path="initrd",
            kernel_path="vmlinuz",
            arch="x86_64",
            osmajor="CentOSStream10",
        ),
        host_requires="<hostRequires/>",
        tasks=[
            TaskRequest(
                name="/example",
                role="SERVERS",
                params=[TaskParamRequest(name="ARGS", value="a")],
                fetch_url="http://example.com/task.tar.gz",
            )
        ],
    )


def test_create_recipeset(arch, recipe_request):
    recipeset = create_recipeset(
        Mock(), RecipeSetRequest(recipes=[recipe_request], priority=TaskPriority.urgent)
    )

    assert recipeset.priority == TaskPriority.urgent
    [recipe] = recipeset.recipes
    assert (recipe.installation.arch, recipe.installation.osmajor) == (arch, "CentOSStream10")
    assert '<system_type value="Machine"/>' in recipe.host_requires
    [task] = recipe.tasks
    assert (task.name, task.fetch_url, task.role) == (
        "/example",
        "http://example.com/task.tar.gz",
        "SERVERS",
    )
    assert [(param.name, param.value) for param in task.params] == [("ARGS", "a")]


def test_create_recipeset_adds_the_guests_of_a_recipe(arch, recipe_request):
    guest_request = GuestRecipeRequest(
        distro=recipe_request.distro,
        host_requires=recipe_request.host_requires,
        tasks=recipe_request.tasks,
        guestname="g",
    )
    request = recipe_request.model_copy(update={"guests": [guest_request]})

    recipeset = create_recipeset(Mock(), RecipeSetRequest(recipes=[request]))

    host, guest = recipeset.recipes
    assert host.guests == [guest]
    assert (guest.guestname, recipeset.ttasks) == ("g", 2)


def test_create_recipeset_adds_a_package_once_when_two_names_are_the_same_row(
    arch, recipe_request, monkeypatch
):
    package = TaskPackage(package="libbeer")
    monkeypatch.setattr(TaskPackage, "lazy_create", Mock(return_value=package))
    request = recipe_request.model_copy(update={"packages": ["libbeer", "libbeer "]})

    recipeset = create_recipeset(Mock(), RecipeSetRequest(recipes=[request]))

    assert recipeset.recipes[0].custom_packages == [package]


@pytest.mark.parametrize(
    ("reservation", "duration", "when"),
    [
        (ReservationRequest(), 86400, RecipeReservationCondition.always),
        (ReservationRequest(duration=300, when="onfail"), 300, RecipeReservationCondition.onfail),
    ],
)
def test_create_recipeset_reserves_the_system(arch, recipe_request, reservation, duration, when):
    request = recipe_request.model_copy(update={"reservation": reservation})

    recipeset = create_recipeset(Mock(), RecipeSetRequest(recipes=[request]))

    reservation_request = recipeset.recipes[0].reservation_request
    assert (reservation_request.duration, reservation_request.when) == (duration, when)


@pytest.mark.parametrize("task", [None, Task(name="/missing", valid=False)])
def test_create_recipeset_leaves_out_missing_tasks_if_allowed(
    arch, recipe_request, monkeypatch, task
):
    monkeypatch.setattr(TaskRepository, "get_by_name", Mock(return_value=task))
    tasks = [TaskRequest(name="/missing"), *recipe_request.tasks]
    request = RecipeSetRequest(recipes=[recipe_request.model_copy(update={"tasks": tasks})])

    with pytest.raises(InvalidError, match=r"Invalid task.*: /missing"):
        create_recipeset(Mock(), request)
    recipeset = create_recipeset(Mock(), request, ignore_missing_tasks=True)

    assert [task.name for task in recipeset.recipes[0].tasks] == ["/example"]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {
                "distro": DistroRequest(
                    tree_url=None, initrd_path=None, kernel_path=None, arch="vax", osmajor=None
                )
            },
            "No arch matches: vax",
        ),
        ({"tasks": []}, "a recipe with no tasks"),
        ({"ks_meta": "'"}, "Error parsing ks_meta"),
        (
            {"distro": '<distroRequires><distro_name op="bork" value="x"/></distroRequires>'},
            "Error in distroRequires",
        ),
        ({"reservation": ReservationRequest(duration=-5)}, "at least 1 second"),
    ],
)
def test_create_recipeset_rejects_an_invalid_recipe(arch, recipe_request, changes, message):
    request = recipe_request.model_copy(update=changes)

    with pytest.raises(InvalidError, match=message):
        create_recipeset(Mock(), RecipeSetRequest(recipes=[request]))


@pytest.mark.parametrize(
    "condition",
    [
        '<hostname op="bork" value="x"/>',
        '<memory op="&gt;" value="x"/>',
        '<cpu><flag op="bork" value="x"/></cpu>',
        '<disk><size op="&gt;" value="1" units="bork"/></disk>',
        '<system><added op="=" value="bork"/></system>',
    ],
)
def test_create_recipeset_rejects_an_invalid_host_condition(arch, recipe_request, condition):
    host_requires = f"<hostRequires>{condition}</hostRequires>"
    request = recipe_request.model_copy(update={"host_requires": host_requires})

    with pytest.raises(InvalidError, match="Error in hostRequires"):
        create_recipeset(Mock(), RecipeSetRequest(recipes=[request]))


@pytest.mark.parametrize(
    ("model", "method", "changes"),
    [
        (
            SystemPool,
            "by_name",
            {"host_requires": '<hostRequires><pool op="=" value="x"/></hostRequires>'},
        ),
        (DistroTree, "by_filter", {"distro": "<distroRequires/>"}),
    ],
)
def test_create_recipeset_does_not_hide_a_database_failure(
    arch, recipe_request, monkeypatch, model, method, changes
):
    failure = OperationalError("SELECT 1", {}, Exception("server has gone away"))
    monkeypatch.setattr(model, method, Mock(side_effect=failure))
    request = recipe_request.model_copy(update=changes)

    with pytest.raises(OperationalError):
        create_recipeset(Mock(), RecipeSetRequest(recipes=[request]))


def test_create_reserve_job_reserves_for_a_day_by_default(default_tag, monkeypatch):
    candidates = Mock(return_value=Mock(count=Mock(return_value=1)))
    monkeypatch.setattr(MachineRecipe, "hypothetical_candidate_systems", candidates)
    monkeypatch.setattr(TaskRepository, "get_by_name", lambda self, name: Task(name=name))
    osversion = OSVersion(osmajor=OSMajor(osmajor="Fedora44"), osminor="0")
    distro = Distro(name="Fedora-44", osversion=osversion)
    distro_tree = DistroTree(distro=distro, arch=Arch(arch="x86_64"))

    job = create_reserve_job(Mock(), User(user_name="user"), [distro_tree], ReserveOptions())

    reserve_task = job.recipesets[0].recipes[0].tasks[1]
    assert [(param.name, param.value) for param in reserve_task.params] == [
        ("RESERVETIME", "86400")
    ]
    assert job.whiteboard == (
        "Reserve Workflow provision of distro Fedora-44 on any system for 86400 seconds"
    )
