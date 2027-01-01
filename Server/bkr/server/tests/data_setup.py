# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import inspect
import itertools
import logging
import os
import unittest
import uuid
from unittest import mock

import lxml.etree
import netaddr
from sqlalchemy import insert, select, text
from sqlalchemy.orm.exc import NoResultFound

from bkr.common.helpers import utcnow
from bkr.server import config, dynamic_virt
from bkr.server.database import get_engine, session
from bkr.server.model import (
    Arch,
    CommandStatus,
    ConfigItem,
    Device,
    DeviceClass,
    Distro,
    DistroTag,
    DistroTree,
    DistroTreeImage,
    DistroTreeRepo,
    ExcludeOSMajor,
    ExcludeOSVersion,
    Group,
    GroupMembershipType,
    GuestRecipe,
    GuestResource,
    Hypervisor,
    ImageType,
    Installation,
    Job,
    KernelType,
    Key,
    LabController,
    LabControllerDistroTree,
    LogRecipe,
    LogRecipeTask,
    LogRecipeTaskResult,
    MachineRecipe,
    OpenStackRegion,
    OSMajor,
    OSMajorInstallOptions,
    OSVersion,
    Permission,
    Power,
    PowerType,
    Product,
    RecipeReservationRequest,
    RecipeSet,
    RecipeTask,
    RecipeTaskResult,
    Reservation,
    ReservationDuration,
    RetentionTag,
    System,
    SystemAccessPolicy,
    SystemActivity,
    SystemPermission,
    SystemPool,
    SystemResource,
    SystemSchedulerStatus,
    SystemStatus,
    SystemStatusDuration,
    SystemType,
    Task,
    TaskPackage,
    TaskPriority,
    TaskResult,
    TaskStatus,
    TaskType,
    User,
    VirtResource,
    Watchdog,
)
from bkr.server.model.types import mac_unix_padded_dialect
from bkr.server.retention_tags import service as retention_tags
from bkr.server.retention_tags.repository import RetentionTagRepository
from bkr.server.tasks.repository import TaskRepository

log = logging.getLogger(__name__)

ADMIN_USER = "admin"
ADMIN_PASSWORD = "testing"
ADMIN_EMAIL_ADDRESS = "admin@example.com"


def setup_model(override=True):
    from bkr.server.tools.init import init_db, populate_db

    engine = get_engine()
    db_name = engine.url.database
    if db_name:  # it will be None for in-memory sqlite
        connection = engine.connect()
        if override:
            log.info("Dropping database %s", db_name)
            connection.execute(text("DROP DATABASE IF EXISTS %s" % db_name))
        log.info("Creating database %s", db_name)
        connection.execute(text("CREATE DATABASE %s" % db_name))
        connection.invalidate()  # can't reuse this one
        del connection
    log.info("Initialising model")
    init_db(engine)
    populate_db(
        user_name=ADMIN_USER, password=ADMIN_PASSWORD, user_email_address=ADMIN_EMAIL_ADDRESS
    )


_counter = itertools.count()


def unique_name(pattern):
    """
    Pass a %-format pattern, such as 'user%s', to generate a name that is
    unique within this test run.
    """
    # time.time() * 1000 is no good, KVM guest wall clock is too dodgy
    # so we just use a global counter instead
    # http://29a.ch/2009/2/20/atomic-get-and-increment-in-python
    return pattern % next(_counter)


def create_product(product_name=None):
    if product_name is None:
        product_name = unique_name("product%s")
    return Product.lazy_create(name=product_name)


def create_distro_tag(tag=None):
    if tag is None:
        tag = unique_name("tag%s")
    return DistroTag.lazy_create(tag=tag)


def create_labcontroller(fqdn=None, user=None):
    if fqdn is None:
        fqdn = unique_name("lab%s.testdata.invalid")
    try:
        lc = LabController.by_name(fqdn)
    except NoResultFound:
        if user is None:
            user = User(user_name="host/%s" % fqdn, email_address="root@%s" % fqdn)
        lc = LabController(fqdn=fqdn)
        lc.user = user
        session.add(lc)
        group = Group.by_name("lab_controller")
        group.add_member(user, service="testdata")
        # Need to ensure it is inserted now, since we aren't using lazy_create
        # here so a subsequent call to create_labcontroller could try and
        # create the same LC again.
        session.flush()
        return lc
    log.debug("labcontroller %s already exists" % fqdn)
    return lc


def create_user(
    user_name=None,
    password=None,
    display_name=None,
    email_address=None,
    notify_job_completion=True,
    notify_broken_system=True,
    notify_group_membership=True,
    notify_reservesys=True,
):
    if user_name is None:
        user_name = unique_name("user%s")
    if display_name is None:
        display_name = user_name
    if email_address is None:
        email_address = "%s@example.com" % user_name
    user = User.lazy_create(user_name=user_name)
    user.display_name = display_name
    user.email_address = email_address
    if password:
        user.password = password
    user.notify_job_completion = notify_job_completion
    user.notify_broken_system = notify_broken_system
    user.notify_group_membership = notify_group_membership
    user.notify_reservesys = notify_reservesys
    log.debug("Created user %r", user)
    return user


def create_admin(user_name=None, **kwargs):
    if user_name is None:
        user_name = unique_name("admin%s")
    user = create_user(user_name=user_name, **kwargs)
    group = Group.by_name("admin")
    group.add_member(user, service="testdata")
    return user


def add_system_lab_controller(system, lc):
    system.lab_controller = lc


def create_group(
    permissions=None,
    group_name=None,
    display_name=None,
    owner=None,
    membership_type=GroupMembershipType.normal,
    root_password=None,
):
    if group_name is None:
        group_name = unique_name("group%s")
    group = Group.lazy_create(group_name=group_name)
    group.root_password = root_password
    if display_name is None:
        group.display_name = "Group %s display name" % group_name
    else:
        group.display_name = display_name

    group.membership_type = membership_type
    if group.membership_type == GroupMembershipType.ldap:
        assert owner is None, "LDAP groups cannot have owners"
    if not owner:
        owner = create_user(user_name=unique_name("group_owner_%s"))
    group.add_member(owner, is_owner=True, service="testdata")

    if permissions:
        group.permissions.extend(Permission.by_name(name) for name in permissions)
    return group


def create_permission(name=None):
    if not name:
        name = unique_name("permission%s")
    permission = Permission(name)
    session.add(permission)
    return permission


def add_pool_to_system(system, pool):
    system.pools.append(pool)


def create_distro(
    name=None,
    osmajor="DansAwesomeLinux6",
    osminor="9",
    arches=None,
    tags=None,
    harness_dir=True,
    osmajor_installopts=None,
    date_created=None,
):
    osmajor = OSMajor.lazy_create(osmajor=osmajor)
    osversion = OSVersion.lazy_create(osmajor=osmajor, osminor=osminor)
    if arches:
        # list arches may contains unicode name or instance
        # Comparing instance to attribute is prohibited in SQLAlchemy 1.1 and later
        osversion.arches = [
            Arch.by_name(arch.arch if isinstance(arch, Arch) else arch) for arch in arches
        ]
    if not name:
        name = unique_name("%s.%s-%%s" % (osmajor, osminor))
    distro = Distro.lazy_create(name=name, osversion=osversion)
    if date_created is not None:
        distro.date_created = date_created
    if tags:
        distro.add_imported_tags(create_distro_tag(tag) for tag in tags)
        session.flush()
    # add distro wide install options, if any
    if osmajor_installopts:
        for arch in arches or []:
            io = OSMajorInstallOptions.lazy_create(
                osmajor_id=osmajor.id, arch_id=Arch.by_name(arch).id
            )
            io.ks_meta = osmajor_installopts.get("ks_meta", "")
            io.kernel_options = osmajor_installopts.get("kernel_options", "")
            io.kernel_options_post = osmajor_installopts.get("kernel_options_post", "")

    log.debug("Created distro %r", distro)
    if harness_dir:
        harness_dir = os.path.join(config.get("basepath.harness"), distro.osversion.osmajor.osmajor)
        if not os.path.exists(harness_dir):
            os.makedirs(harness_dir)
    return distro


def create_distro_tree(
    distro=None,
    distro_name=None,
    osmajor="DansAwesomeLinux6",
    osminor="9",
    distro_tags=None,
    arch="i386",
    variant="Server",
    lab_controllers=None,
    urls=None,
    harness_dir=True,
    osmajor_installopts_arch=None,
    date_created=None,
    **kwargs,
):
    if distro is None:
        distro = create_distro(
            name=distro_name,
            osmajor=osmajor,
            osminor=osminor,
            tags=distro_tags,
            harness_dir=harness_dir,
            date_created=date_created,
        )
    distro_tree = DistroTree(distro=distro, arch=Arch.lazy_create(arch=arch), variant=variant)
    session.add(distro_tree)
    if date_created is not None:
        distro_tree.date_created = date_created
    if distro_tree.arch not in distro.osversion.arches:
        distro.osversion.arches.append(distro_tree.arch)
    distro_tree.repos.append(DistroTreeRepo(repo_id=variant, repo_type="variant", path=""))
    distro_tree.images.append(
        DistroTreeImage(
            image_type=ImageType.kernel,
            kernel_type=KernelType.by_name("default"),
            path="pxeboot/vmlinuz",
        )
    )
    distro_tree.images.append(
        DistroTreeImage(
            image_type=ImageType.initrd,
            kernel_type=KernelType.by_name("default"),
            path="pxeboot/initrd",
        )
    )
    session.flush()  # to get an id
    # make it available in all lab controllers by default
    if lab_controllers is None:
        lab_controllers = LabController.query
    add_distro_tree_to_labs(distro_tree, lab_controllers, urls=urls)

    if osmajor_installopts_arch:
        io = OSMajorInstallOptions.lazy_create(
            osmajor_id=distro_tree.distro.osversion.osmajor.id, arch_id=distro_tree.arch.id
        )
        io.ks_meta = osmajor_installopts_arch.get("ks_meta", "")
        io.kernel_options = osmajor_installopts_arch.get("kernel_options", "")
        io.kernel_options_post = osmajor_installopts_arch.get("kernel_options_post", "")

    log.debug("Created distro tree %r", distro_tree)
    return distro_tree


def add_distro_tree_to_labs(distro_tree, lab_controllers, urls=None):
    rows = [
        {"distro_tree_id": distro_tree.id, "lab_controller_id": lab_controller.id, "url": url}
        for lab_controller in lab_controllers
        for url in (default_distro_tree_urls(distro_tree, lab_controller) if urls is None else urls)
    ]
    # Instead of using the LabControllerDistroTree model like normal,
    # we hack the rows directly into the database. This is specifically to
    # avoid firing the mark_systems_pending_when_distro_tree_added_to_lab
    # event listener, which is not necessary when we are setting up test data,
    # and can be potentially quite expensive.
    if rows:
        session.execute(insert(LabControllerDistroTree), rows)
    session.expire(distro_tree, ["lab_controller_assocs"])


def default_distro_tree_urls(distro_tree, lab_controller):
    return [
        "%s://%s%s/distros/%s/%s/%s/os/"
        % (
            scheme,
            lab_controller.fqdn,
            (scheme == "nfs" and ":") or "",
            distro_tree.distro.name,
            distro_tree.variant,
            distro_tree.arch.arch,
        )
        for scheme in ["nfs", "http", "ftp"]
    ]


def get_test_name():
    """Inspects the stack and guess the possible caller name from our test suite."""
    # Explicitly delete references to frames to avoid cycles
    try:
        curframe = inspect.currentframe()
        outerframes = inspect.getouterframes(curframe, 2)
        test_name = "testdata"
        for outerframe in outerframes:  # to the top!!
            try:
                possible_testframe = outerframe[0]
                locals = inspect.getargvalues(possible_testframe)[3]
                if "self" in locals:
                    test_case = locals["self"]
                    if isinstance(test_case, unittest.TestCase):
                        # Trim for test class and test name to avoid
                        # unrealistic long names
                        test_name = ".".join(test_case.id().split(".")[-2:])
                        break
            finally:
                del possible_testframe
    finally:
        del curframe
    return test_name


def create_system(
    arch="i386",
    type=SystemType.machine,
    status=None,
    owner=None,
    fqdn=None,
    shared=True,
    exclude_osmajor=(),
    exclude_osversion=(),
    hypervisor=None,
    kernel_type=None,
    date_added=None,
    return_existing=False,
    private=False,
    with_power=True,
    lab_controller=None,
    **kw,
):
    if owner is None:
        owner = create_user()
    if fqdn is None:
        name = get_test_name()
        fqdn = unique_name("system%s." + name.replace("_", "."))
    if status is None:
        status = SystemStatus.automated if lab_controller is not None else SystemStatus.manual

    if System.query.filter(System.fqdn == fqdn).count():
        if return_existing:
            system = System.query.filter(System.fqdn == fqdn).one()
            for property, value in kw.items():
                setattr(system, property, value)
        else:
            raise ValueError("Attempted to create duplicate system %s" % fqdn)
    else:
        system = System(
            fqdn=fqdn, type=type, owner=owner, status=status, lab_controller=lab_controller, **kw
        )
        session.add(system)

    # Normally the system would be "idle" when first added, and then becomes
    # "pending" when a user flips it to Automated status. But for simplicity in
    # the tests, we will just force it back to "idle" here since we know we
    # just created it. This lets a subsequent call to the scheduler pick it up
    # immediately, without going through an iteration of
    # schedule_pending_systems() first.
    system.scheduler_status = SystemSchedulerStatus.idle

    if date_added is not None:
        system.date_added = date_added
    system.custom_access_policy = SystemAccessPolicy()
    if not private:
        system.custom_access_policy.add_rule(SystemPermission.view, everybody=True)
    if shared:
        system.custom_access_policy.add_rule(permission=SystemPermission.reserve, everybody=True)
    if isinstance(arch, list):
        for a in arch:
            system.arch.append(Arch.by_name(a))
            system.excluded_osmajor.extend(
                ExcludeOSMajor(arch=Arch.by_name(a), osmajor=osmajor) for osmajor in exclude_osmajor
            )
            system.excluded_osversion.extend(
                ExcludeOSVersion(arch=Arch.by_name(a), osversion=osversion)
                for osversion in exclude_osversion
            )
    elif arch is not None:
        if Arch.by_name(arch) not in system.arch:
            system.arch.append(Arch.by_name(arch))
        system.excluded_osmajor.extend(
            ExcludeOSMajor(arch=Arch.by_name(arch), osmajor=osmajor) for osmajor in exclude_osmajor
        )
        system.excluded_osversion.extend(
            ExcludeOSVersion(arch=Arch.by_name(arch), osversion=osversion)
            for osversion in exclude_osversion
        )
    if with_power:
        configure_system_power(system)
    if hypervisor:
        system.hypervisor = Hypervisor.by_name(hypervisor)
    if kernel_type:
        system.kernel_type = KernelType.by_name(kernel_type)
    system.date_modified = utcnow()
    log.debug("Created system %r", system)
    return system


def create_system_pool(
    name=None, description="A system Pool", owning_group=None, owning_user=None, systems=None
):
    if owning_group and owning_user:
        raise ValueError("Must supply either an owning user or an owning group")
    if not owning_group and not owning_user:
        owning_user = create_user()
    if name is None:
        name = unique_name("test-system-pool-%s")
    pool = SystemPool(
        name=name,
        description=description,
        owning_group=owning_group,
        owning_user=owning_user,
        systems=systems or [],
    )
    session.add(pool)
    pool.access_policy = SystemAccessPolicy()
    pool.access_policy.add_rule(SystemPermission.view, everybody=True)
    log.debug("Created System Pool %s", pool.name)
    return pool


def configure_system_power(
    system, power_type="ilo", address=None, user=None, password=None, power_id=None
):
    if address is None:
        address = "%s_power_address" % system.fqdn
    if user is None:
        user = "%s_power_user" % system.fqdn
    if password is None:
        password = "%s_power_password" % system.fqdn
    if power_id is None:
        power_id = unique_name("%s")
    system.power = Power(
        power_type=get_power_type(power_type),
        power_address=address,
        power_id=power_id,
        power_user=user,
        power_passwd=password,
    )


def create_system_activity(user=None, **kw):
    if not user:
        user = create_user()
    activity = SystemActivity(
        user, "WEBUI", "Changed", "Loaned To", unique_name("random_%s"), user.user_name
    )
    session.add(activity)
    return activity


def create_system_status_history(system, statuses):
    """For *statuses* pass a list of tuples of (status, start_time)."""
    ssd = SystemStatusDuration(status=statuses[0][0], start_time=statuses[0][1])
    for status, start_time in statuses[1:]:
        ssd.finish_time = start_time
        system.status_durations.append(ssd)
        ssd = SystemStatusDuration(status=status, start_time=start_time)
    ssd.finish_time = utcnow()
    system.status_durations.append(ssd)
    # last one should be its current status
    system.status_durations.append(
        SystemStatusDuration(status=system.status, start_time=ssd.finish_time)
    )


def create_task(
    name=None,
    exclude_arches=None,
    exclusive_arches=None,
    exclude_osmajors=None,
    exclusive_osmajors=None,
    version="1.0-1",
    uploader=None,
    owner=None,
    priority="Manual",
    valid=None,
    path=None,
    description=None,
    requires=None,
    runfor=None,
    type=None,
    avg_time=1200,
):
    if name is None:
        name = unique_name("/distribution/test_task_%s")
    if path is None:
        path = "/mnt/tests/%s" % name
    if description is None:
        description = unique_name("description%s")
    if uploader is None:
        uploader = create_user(user_name="task-uploader%s" % name.replace("/", "-"))
    if owner is None:
        owner = "task-owner%s@example.invalid" % name.replace("/", "-")
    if valid is None:
        valid = True
    rpm = "example%s-%s.noarch.rpm" % (name.replace("/", "-"), version)

    task = Task(name=name)
    task.rpm = rpm
    task.version = version
    task.uploader = uploader
    task.owner = owner
    task.priority = priority
    task.valid = valid
    task.path = path
    task.description = description
    task.avg_time = avg_time
    task.license = "GPLv99+"
    if type:
        for t in type:
            task.types.append(TaskType.lazy_create(type=t))
    if exclude_arches:
        for arch in exclude_arches:
            task.excluded_arches.append(Arch.by_name(arch))
    if exclusive_arches:
        for arch in exclusive_arches:
            task.exclusive_arches.append(Arch.by_name(arch))
    if exclude_osmajors:
        for osmajor in exclude_osmajors:
            task.excluded_osmajors.append(OSMajor.lazy_create(osmajor=osmajor))
    if exclusive_osmajors:
        for osmajor in exclusive_osmajors:
            task.exclusive_osmajors.append(OSMajor.lazy_create(osmajor=osmajor))
    if requires:
        for require in requires:
            tp = TaskPackage.lazy_create(package=require)
            task.required.append(tp)
    if runfor:
        for run in runfor:
            task.runfor.append(TaskPackage.lazy_create(package=run))
    session.add(task)
    session.flush()
    log.debug("Created task %s", task.name)
    return task


def create_tasks(xmljob):
    # Add all tasks that the xml specifies
    names = set()
    for task in xmljob.xpath("recipeSet/recipe/task"):
        names.add(task.get("name"))
    for name in names:
        if not Task.query.filter(Task.name == name).count():
            create_task(name=name)


def create_recipe(
    distro_tree=None,
    task_list=None,
    task_name="/distribution/reservesys",
    num_tasks=None,
    whiteboard=None,
    role=None,
    ks_meta=None,
    cls=MachineRecipe,
    **kwargs,
):
    recipe = cls()
    recipe.ks_meta = ks_meta
    recipe.whiteboard = whiteboard
    recipe.distro_tree = distro_tree
    recipe.role = role or "STANDALONE"
    custom_distro = kwargs.get("custom_distro", False)

    if not custom_distro:
        if not distro_tree:
            distro_tree = create_distro_tree(**kwargs)
        recipe.distro_tree = distro_tree
        recipe.installation = recipe.distro_tree.create_installation_from_tree()
        recipe.distro_requires = lxml.etree.tostring(recipe.distro_tree.to_xml(), encoding=str)
    else:
        name = kwargs.get("distro_name", "MyAwesomeLinux1.0")
        tree_url = kwargs.get("tree_url", "ftp://dummylab.example.com/distros/MyAwesomeLinux1/")
        initrd_path = kwargs.get("initrd_path", "pxeboot/initrd")
        kernel_path = kwargs.get("kernel_path", "pxeboot/vmlinuz")
        arch = kwargs.get("arch", "i386")
        variant = kwargs.get("variant", "Server")
        osmajor = kwargs.get("osmajor", "DansAwesomeLinux6")
        osminor = kwargs.get("osminor", "0")
        arch = Arch.by_name(arch)
        recipe.installation = Installation(
            tree_url=tree_url,
            initrd_path=initrd_path,
            kernel_path=kernel_path,
            arch=arch,
            distro_name=name,
            osmajor=osmajor,
            osminor=osminor,
            variant=variant,
        )

    if kwargs.get("reservesys", False):
        recipe.reservation_request = RecipeReservationRequest(
            ReservationDuration.from_seconds(kwargs.get("reservesys_duration"))
        )

    if num_tasks:
        task_list = [create_task() for i in range(num_tasks)]
    if not task_list:  # don't specify a task_list and a task_name...
        task = TaskRepository(session).get_by_name(task_name) or create_task(name=task_name)
        task_list = [task]
    for t in task_list:
        rt = RecipeTask.from_task(t)
        rt.role = "STANDALONE"
        recipe.add_task(rt)
    return recipe


def create_guestrecipe(host, guestname=None, **kwargs):
    guestrecipe = create_recipe(cls=GuestRecipe, **kwargs)
    guestrecipe.guestname = guestname
    host.guests.append(guestrecipe)
    return guestrecipe


def get_task(name):
    return session.scalars(select(Task).where(Task.name == name)).one()


def get_retention_tag(tag):
    return session.scalars(select(RetentionTag).where(RetentionTag.tag == tag)).one()


def get_default_retention_tag():
    return RetentionTagRepository(session).get_default()


def get_key_type(key_name):
    return session.scalars(select(Key).where(Key.key_name == key_name)).one()


def get_power_type(name):
    return session.scalars(select(PowerType).where(PowerType.name == name)).one()


def get_setting(name):
    return session.scalars(select(ConfigItem).where(ConfigItem.name == name)).one()


def create_retention_tag(name=None, default=False, needs_product=False):
    if name is None:
        name = unique_name("tag%s")
    new_tag = RetentionTag(tag=name, needs_product=needs_product)
    session.add(new_tag)
    if default:
        retention_tags.set_default(session, new_tag)
    return new_tag


def create_job_for_recipes(recipes, **kwargs):
    recipeset = create_recipeset_for_recipes(recipes, **kwargs)
    return create_job_for_recipesets([recipeset], **kwargs)


def create_job_for_recipesets(
    recipesets,
    owner=None,
    whiteboard=None,
    cc=None,
    product=None,
    retention_tag=None,
    group=None,
    submitter=None,
    **kwargs,
):
    if retention_tag is None:
        retention_tag = get_retention_tag("scratch")  # Don't use default, unpredictable
    else:
        retention_tag = get_retention_tag(retention_tag)

    if owner is None:
        owner = create_user()
    if whiteboard is None:
        whiteboard = unique_name("job %s")
    job = Job(
        whiteboard=whiteboard,
        recipesets=recipesets,
        owner=owner,
        retention_tag=retention_tag,
        group=group,
        product=product,
        submitter=submitter,
    )
    if cc is not None:
        job.cc = cc
    session.add(job)
    session.flush()
    log.debug("Created %s", job.t_id)
    return job


def create_recipeset_for_recipes(recipes, priority=None, queue_time=None, **kwargs):
    if priority is None:
        priority = TaskPriority.default_priority()
    recipe_set = RecipeSet(recipes, priority=priority)
    if queue_time is not None:
        recipe_set.queue_time = queue_time
    return recipe_set


def create_job(
    num_recipesets=1,
    num_recipes=1,
    num_guestrecipes=0,
    whiteboard=None,
    recipe_whiteboard=None,
    **kwargs,
):
    if kwargs.get("distro_tree") is None:
        kwargs["distro_tree"] = create_distro_tree(**kwargs)
    recipesets = []
    for _ in range(num_recipesets):
        recipes = [
            create_recipe(whiteboard=recipe_whiteboard, **kwargs) for _ in range(num_recipes)
        ]
        guestrecipes = [
            create_guestrecipe(host=recipes[0], whiteboard=recipe_whiteboard, **kwargs)
            for _ in range(num_guestrecipes)
        ]
        recipesets.append(create_recipeset_for_recipes(recipes + guestrecipes, **kwargs))
    return create_job_for_recipesets(recipesets, whiteboard=whiteboard, **kwargs)


def create_running_job(**kwargs):
    job = create_job(**kwargs)
    mark_job_running(job, **kwargs)
    return job


def create_completed_job(**kwargs):
    job = create_job(**kwargs)
    mark_job_complete(job, **kwargs)
    return job


def create_installing_job(**kwargs):
    job = create_job(**kwargs)
    mark_job_installing(job, **kwargs)
    return job


def create_scheduled_job(**kwargs):
    job = create_job(**kwargs)
    mark_job_scheduled(job, **kwargs)
    return job


def create_queued_job(**kwargs):
    job = create_job(**kwargs)
    mark_job_queued(job, **kwargs)
    return job


def create_waiting_job(**kwargs):
    job = create_job(**kwargs)
    mark_job_waiting(job, **kwargs)
    return job


def mark_recipe_complete(
    recipe,
    result=TaskResult.pass_,
    task_status=TaskStatus.completed,
    start_time=None,
    finish_time=None,
    only=False,
    server_log=False,
    **kwargs,
):

    mark_recipe_tasks_finished(
        recipe,
        result=result,
        task_status=task_status,
        start_time=start_time,
        finish_time=finish_time,
        only=only,
        server_log=server_log,
        **kwargs,
    )
    recipe.recipeset.job.update_status()
    if finish_time:
        recipe.finish_time = finish_time
    if recipe.reservation_request:
        recipe.extend(0)
        recipe.recipeset.job.update_status()
    if isinstance(recipe.resource, VirtResource):
        recipe.resource.instance_deleted = utcnow()
    if hasattr(recipe.resource, "system"):
        # Similar to the hack in mark_recipe_waiting, we do not want beaker-provision
        # to try and run the power commands that were just enqueued.
        session.flush()
        for cmd in recipe.resource.system.command_queue:
            if cmd.status == CommandStatus.queued:
                cmd.change_status(CommandStatus.running)
                cmd.change_status(CommandStatus.completed)
    log.debug("Marked %s as complete with result %s", recipe.t_id, result)


def mark_recipe_tasks_finished(
    recipe,
    result=TaskResult.pass_,
    task_status=TaskStatus.completed,
    start_time=None,
    finish_time=None,
    only=False,
    server_log=False,
    num_tasks=None,
    **kwargs,
):

    # we accept result=None to mean: don't add any results to recipetasks
    assert result is None or result in TaskResult
    start_time = start_time or utcnow()
    finish_time = finish_time or utcnow()
    if not only:
        mark_recipe_running(recipe, start_time=start_time, task_start_time=start_time, **kwargs)

    # Need to make sure recipe.watchdog has been persisted, since we delete it
    # below when the recipe completes and sqlalchemy will barf on deleting an
    # instance that hasn't been persisted.
    session.flush()

    if not server_log:
        recipe.log_server = recipe.recipeset.lab_controller.fqdn
        recipe.logs = [LogRecipe(path="recipe_path", filename="dummy.txt")]
    else:
        recipe.log_server = "dummy-archive-server"
        recipe.logs = [
            LogRecipe(
                server="http://dummy-archive-server/beaker/",
                path="recipe_path",
                filename="dummy.txt",
            )
        ]

    if not server_log:
        rt_log = lambda: LogRecipeTask(path="tasks", filename="dummy.txt")
    else:
        rt_log = lambda: LogRecipeTask(
            server="http://dummy-archive-server/beaker/", path="tasks", filename="dummy.txt"
        )
    if not server_log:
        rtr_log = lambda: LogRecipeTaskResult(path="/", filename="result.txt")
    else:
        rtr_log = lambda: LogRecipeTaskResult(
            server="http://dummy-archive-server/beaker/", path="/", filename="result.txt"
        )

    for recipe_task in recipe.tasks[:num_tasks]:
        if recipe_task.start_time is None:
            recipe_task.start_time = start_time
        if result is not None:
            rtr = RecipeTaskResult(
                path=recipe_task.name, result=result, log="(%s)" % result, score=0
            )
            rtr.start_time = start_time
            rtr.logs = [rtr_log()]
            recipe_task.results.append(rtr)
        recipe_task.logs = [rt_log()]
        recipe_task.finish_time = finish_time
        recipe_task._change_status(task_status)
        recipe.recipeset.job._mark_dirty()
    log.debug(
        "Marked %s tasks in %s as %s with result %s",
        num_tasks or "all",
        recipe.t_id,
        task_status,
        result,
    )


def mark_job_complete(job, finish_time=None, only=False, **kwargs):
    if not only:
        for recipe in job.all_recipes:
            mark_recipe_running(recipe, **kwargs)
    for recipe in job.all_recipes:
        mark_recipe_complete(recipe, finish_time=finish_time, only=True, **kwargs)
        if finish_time:
            recipe.resource.reservation.finish_time = finish_time
            recipe.finish_time = finish_time


def mark_recipe_scheduled(
    recipe,
    start_time=None,
    system=None,
    fqdn=None,
    mac_address=None,
    lab_controller=None,
    virt=False,
    instance_id=None,
    network_id=None,
    subnet_id=None,
    router_id=None,
    floating_ip=None,
    **kwargs,
):
    recipe.process()
    recipe.queue()
    recipe.schedule()
    if not recipe.resource:
        if isinstance(recipe, MachineRecipe):
            if virt:
                if not lab_controller:
                    lab_controller = create_labcontroller(fqdn="dummylab.example.invalid")
                if not instance_id:
                    instance_id = uuid.uuid4()
                if not network_id:
                    network_id = uuid.uuid4()
                if not subnet_id:
                    subnet_id = uuid.uuid4()
                if not router_id:
                    router_id = uuid.uuid4()
                if not floating_ip:
                    floating_ip = netaddr.IPAddress("169.254.0.0")
                recipe.resource = VirtResource(
                    instance_id, network_id, subnet_id, router_id, floating_ip, lab_controller
                )
                recipe.resource.instance_created = utcnow()
                recipe.recipeset.lab_controller = lab_controller
            else:
                if not system:
                    if not lab_controller:
                        lab_controller = create_labcontroller(fqdn="dummylab.example.invalid")
                    system = create_system(
                        arch=recipe.arch.arch, fqdn=fqdn, lab_controller=lab_controller
                    )
                recipe.resource = SystemResource(system=system)
                recipe.resource.allocate()
                recipe.resource.reservation.start_time = start_time or utcnow()
                recipe.recipeset.lab_controller = system.lab_controller
        elif isinstance(recipe, GuestRecipe):
            recipe.resource = GuestResource()
            recipe.resource.allocate()
            if mac_address is not None:
                recipe.resource.mac_address = netaddr.EUI(
                    mac_address, dialect=mac_unix_padded_dialect
                )
    if recipe.distro_tree and not recipe.distro_tree.url_in_lab(recipe.recipeset.lab_controller):
        add_distro_tree_to_labs(recipe.distro_tree, [recipe.recipeset.lab_controller])
    recipe.watchdog = Watchdog()
    log.debug("Marked %s as scheduled with system %s", recipe.t_id, recipe.resource.fqdn)


def mark_job_scheduled(job, **kwargs):
    for recipeset in job.recipesets:
        for recipe in recipeset.recipes:
            mark_recipe_scheduled(recipe, **kwargs)


def mark_recipe_waiting(recipe, start_time=None, only=False, **kwargs):
    if start_time is None:
        start_time = utcnow()
    if not only:
        mark_recipe_scheduled(recipe, start_time=start_time, **kwargs)
    recipe.start_time = start_time
    with mock.patch("bkr.server.dynamic_virt.VirtManager", autospec=True):
        recipe.provision()
    if recipe.installation.commands:
        # Because we run a real beaker-provision in the dogfood tests, it will pick
        # up the freshly created configure_netboot commands and try pulling down
        # non-existent kernel+initrd images. When that fails, it will abort our
        # newly created recipe which we don't want. To work around this, we hack
        # the commands to be already completed so that beaker-provision skips them.
        # I would like to have a better solution here...
        session.flush()
        for cmd in recipe.installation.commands:
            cmd.change_status(CommandStatus.running)
            cmd.change_status(CommandStatus.completed)
    else:
        # System without power control, there are no power commands. In the
        # real world the recipe sits in Waiting with no watchdog kill time
        # until someone powers on the system.
        pass
    recipe.waiting()
    recipe.recipeset.job.update_status()
    log.debug("Provisioned %s", recipe.t_id)


def mark_job_waiting(job, **kwargs):
    for recipeset in job.recipesets:
        for recipe in recipeset.recipes:
            mark_recipe_waiting(recipe, **kwargs)


def mark_job_installing(job, **kwargs):
    for recipeset in job.recipesets:
        for recipe in recipeset.recipes:
            mark_recipe_installing(recipe, **kwargs)


def mark_recipe_installing(recipe, only=False, install_started=None, **kwargs):
    if install_started is None:
        install_started = utcnow()
    if not only:
        mark_recipe_waiting(recipe, **kwargs)
    if recipe.installation.commands:
        recipe.installation.rebooted = recipe.start_time
    recipe.installation.install_started = install_started
    recipe.extend(10800)
    recipe.recipeset.job.update_status()
    assert recipe.status == TaskStatus.installing
    log.debug("Started installation for %s", recipe.t_id)


def mark_recipe_installation_finished(
    recipe, fqdn=None, install_finished=None, postinstall_finished=None, **kwargs
):
    if not recipe.resource.fqdn:
        # system reports its FQDN to Beaker in kickstart %post
        if fqdn is None:
            fqdn = "%s-for-recipe-%s" % (recipe.resource.__class__.__name__, recipe.id)
        recipe.resource.fqdn = fqdn
    recipe.installation.install_finished = install_finished or utcnow()
    recipe.installation.postinstall_finished = postinstall_finished or utcnow()
    recipe.recipeset.job.update_status()
    log.debug("Finished installation for %s", recipe.t_id)


def mark_recipe_running(recipe, only=False, task_start_time=None, **kwargs):
    if not only:
        mark_recipe_installing(recipe, **kwargs)
        mark_recipe_installation_finished(recipe, **kwargs)
    recipe.tasks[0].start()
    recipe.tasks[0].start_time = task_start_time or utcnow()
    recipe.recipeset.job.update_status()
    assert recipe.status == TaskStatus.running
    log.debug("Started %s", recipe.tasks[0].t_id)


def mark_job_running(job, **kw):
    for recipe in job.all_recipes:
        mark_recipe_running(recipe, **kw)


def mark_job_queued(job):
    for recipe in job.all_recipes:
        recipe.process()
        recipe.queue()
    job.update_status()
    assert job.status == TaskStatus.queued


def playback_task_results(task, xmltask):
    # Start task
    task.start()
    # Record Result
    task._result(
        TaskResult.from_string(xmltask.get("result")), "/", 0, "(%s)" % xmltask.get("result")
    )
    # Stop task
    if xmltask.get("status") == "Aborted":
        task.abort()
    elif xmltask.get("status") == "Cancelled":
        task._abort_cancel(TaskStatus.cancelled)
    else:
        task.stop()


def playback_job_results(job, xmljob):
    for i, xmlrecipeset in enumerate(xmljob.xpath("recipeSet")):
        for j, xmlrecipe in enumerate(xmlrecipeset.xpath("recipe")):
            for l, xmlguest in enumerate(xmlrecipe.xpath("guestrecipe")):
                for k, xmltask in enumerate(xmlguest.xpath("task")):
                    playback_task_results(job.recipesets[i].recipes[j].guests[l].tasks[k], xmltask)
                    job.update_status()
            for k, xmltask in enumerate(xmlrecipe.xpath("task")):
                playback_task_results(job.recipesets[i].recipes[j].tasks[k], xmltask)
                job.update_status()


def create_manual_reservation(system, start=None, finish=None, user=None):
    if start is None:
        start = utcnow()
    if user is None:
        user = create_user()
    system.reservations.append(
        Reservation(start_time=start, finish_time=finish, type="manual", user=user)
    )
    activity = SystemActivity(
        user=user,
        service="WEBUI",
        action="Reserved",
        field_name="User",
        old_value="",
        new_value=user.user_name,
    )
    activity.created = start
    system.activity.append(activity)
    if finish:
        activity = SystemActivity(
            user=user,
            service="WEBUI",
            action="Returned",
            field_name="User",
            old_value=user.user_name,
            new_value="",
        )
        activity.created = finish
        system.activity.append(activity)
    else:
        system.user = user


def unreserve_manual(system, finish=None):
    if finish is None:
        finish = utcnow()
    user = system.open_reservation.user
    activity = SystemActivity(
        user=user,
        service="WEBUI",
        action="Returned",
        field_name="User",
        old_value=user.user_name,
        new_value="",
    )
    activity.created = finish
    system.activity.append(activity)
    system.open_reservation.finish_time = finish


def create_system_loan(system, start=None, finish=None, user=None, comment="Test loan"):
    if user is None:
        user = create_user()
    loan_activity = system.record_activity(
        user=user,
        service="testdata",
        action="Changed",
        field="Loaned To",
        old=system.loaned or "",
        new=user,
    )
    loan_comment_activity = system.record_activity(
        user=user,
        service="testdata",
        action="Changed",
        field="Loan Comment",
        old=system.loan_comment,
        new=comment,
    )
    if start is not None:
        loan_activity.created = start
        loan_comment_activity = start
    if finish is None:
        system.loaned = user
        system.loan_comment = comment
    else:
        return_activity = system.record_activity(
            user=user, service="testdata", action="Changed", field="Loaned To", old=user, new=""
        )
        return_activity.created = finish
        return_comment_activity = system.record_activity(
            user=user,
            service="testdata",
            action="Changed",
            field="Loan Comment",
            old=comment,
            new="",
        )
        return_comment_activity.created = finish


def create_device_class(device_class):
    return DeviceClass.lazy_create(device_class=device_class)


def create_device(device_class=None, **kwargs):
    if device_class is not None:
        kwargs["device_class_id"] = create_device_class(device_class).id
    return Device.lazy_create(**kwargs)


def create_recipe_reservation(user, task_name="/distribution/reservesys", kill_time=0):
    recipe = create_recipe(task_name=task_name)
    create_job_for_recipes([recipe], owner=user)
    mark_recipe_running(recipe)
    recipe.extend(kill_time)
    return recipe


def create_openstack_region():
    # For now we are just assuming there is always one region.
    region = OpenStackRegion.query.first()
    if not region:
        region = OpenStackRegion()
        region.lab_controller = LabController.query.first()


def create_keystone_trust(user):
    trust_id = dynamic_virt.create_keystone_trust(
        trustor_username=os.environ["OPENSTACK_DUMMY_USERNAME"],
        trustor_password=os.environ["OPENSTACK_DUMMY_PASSWORD"],
        trustor_project_name=os.environ["OPENSTACK_DUMMY_PROJECT_NAME"],
        trustor_user_domain_name=os.environ.get("OPENSTACK_DUMMY_USER_DOMAIN_NAME"),
        trustor_project_domain_name=os.environ.get("OPENSTACK_DUMMY_PROJECT_DOMAIN_NAME"),
    )
    user.openstack_trust_id = trust_id
    log.debug("Created OpenStack trust %s for %s", trust_id, user)
