# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import datetime

from sqlalchemy import Column, Integer, Unicode
from sqlalchemy.orm import class_mapper, dynamic_loader, relationship
from sqlalchemy.sql import and_

from bkr.server.bexceptions import (
    BX,
    BeakerException,
    InsufficientSystemPermissions,
    NoChangeException,
    StaleCommandStatusException,
    StaleSystemUserException,
    StaleTaskStatusException,
)
from bkr.server.database import session
from bkr.server.installopts import InstallOptions

from .activity import Activity, ActivityMixin
from .base import DeclarativeMappedObject, MappedObject
from .config import ConfigItem
from .distrolibrary import (
    Arch,
    Distro,
    DistroActivity,
    DistroTag,
    DistroTree,
    DistroTreeActivity,
    DistroTreeImage,
    DistroTreeRepo,
    KernelType,
    LabControllerDistroTree,
    OSMajor,
    OSMajorInstallOptions,
    OSVersion,
    install_options_for_distro,
)
from .identity import (
    ExcludedUserGroup,
    Group,
    GroupActivity,
    Permission,
    SSHPubKey,
    User,
    UserActivity,
    UserGroup,
)
from .installation import Installation, RenderedKickstart
from .inventory import (
    Command,
    Cpu,
    CpuFlag,
    Device,
    DeviceClass,
    Disk,
    ExcludeOSMajor,
    ExcludeOSVersion,
    Hypervisor,
    Key,
    Key_Value_Int,
    Key_Value_String,
    LabInfo,
    Note,
    Numa,
    Power,
    PowerType,
    Provision,
    ProvisionFamily,
    ProvisionFamilyUpdate,
    Reservation,
    System,
    SystemAccessPolicy,
    SystemAccessPolicyRule,
    SystemActivity,
    SystemCc,
    SystemPool,
    SystemPoolActivity,
    SystemStatusDuration,
)
from .lab import LabController, LabControllerActivity
from .migration import DataMigration
from .openstack import OpenStackRegion
from .reviewing import (
    RecipeReviewedState,
    RecipeSetComment,
    RecipeTaskComment,
    RecipeTaskResultComment,
)
from .scheduler import (
    GuestRecipe,
    GuestResource,
    Job,
    JobActivity,
    JobCc,
    Log,
    LogRecipe,
    LogRecipeTask,
    LogRecipeTaskResult,
    MachineRecipe,
    Product,
    Recipe,
    RecipeActivity,
    RecipeKSAppend,
    RecipeRepo,
    RecipeReservationCondition,
    RecipeReservationRequest,
    RecipeResource,
    RecipeSet,
    RecipeSetActivity,
    RecipeTask,
    RecipeTaskParam,
    RecipeTaskResult,
    RetentionTag,
    SystemResource,
    TaskBase,
    VirtResource,
    Watchdog,
)
from .tasklibrary import Task, TaskBugzilla, TaskLibrary, TaskPackage, TaskPropertyNeeded, TaskType
from .types import (
    UUID,
    CommandStatus,
    GroupMembershipType,
    ImageType,
    IPAddress,
    MACAddress,
    RecipeVirtStatus,
    ReleaseAction,
    ResourceType,
    SystemPermission,
    SystemSchedulerStatus,
    SystemStatus,
    SystemType,
    TaskPriority,
    TaskResult,
    TaskStatus,
)

# Delayed property definitions due to circular dependencies
class_mapper(Group).add_properties(
    {
        "dyn_owners": dynamic_loader(
            User,
            secondary=UserGroup.__table__,
            viewonly=True,
            primaryjoin=and_(UserGroup.group_id == Group.group_id, UserGroup.is_owner == True),
        ),
    }
)
class_mapper(LabController).add_property(
    "dyn_systems", dynamic_loader(System, overlaps="systems,lab_controller")
)
class_mapper(System).add_properties(
    {
        # The relationship to 'recipe' is complicated
        # by the polymorphism of SystemResource :-(
        "recipes": relationship(
            Recipe,
            viewonly=True,
            secondary=RecipeResource.__table__.join(SystemResource.__table__),
            secondaryjoin=and_(
                SystemResource.__table__.c.id == RecipeResource.id,
                RecipeResource.recipe_id == Recipe.id,
            ),
        ),
        "dyn_recipes": dynamic_loader(
            Recipe,
            secondary=RecipeResource.__table__.join(SystemResource.__table__),
            secondaryjoin=and_(
                SystemResource.__table__.c.id == RecipeResource.id,
                RecipeResource.recipe_id == Recipe.id,
            ),
            overlaps="system,resource,recipe",
        ),
    }
)
class_mapper(Reservation).add_properties(
    {
        # The relationship to 'recipe' is complicated
        # by the polymorphism of SystemResource :-(
        "recipe": relationship(
            Recipe,
            uselist=False,
            viewonly=True,
            secondary=RecipeResource.__table__.join(SystemResource.__table__),
            secondaryjoin=and_(
                SystemResource.__table__.c.id == RecipeResource.id,
                RecipeResource.recipe_id == Recipe.id,
            ),
        ),
    }
)

## Static list of device_classes -- used by master.kid
# (This is populated by bkr.server.wsgi:init before the first request.)
device_classes = []
