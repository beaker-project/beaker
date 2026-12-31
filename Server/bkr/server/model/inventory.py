# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import urllib.parse
import xml.dom.minidom
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import md5
from typing import TYPE_CHECKING

from sqlalchemy import (
    TEXT,
    VARCHAR,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Unicode,
    UniqueConstraint,
    event,
)
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.ext.associationproxy import association_proxy
from sqlalchemy.ext.hybrid import hybrid_method, hybrid_property
from sqlalchemy.orm import (
    DynamicMapped,
    Mapped,
    aliased,
    contains_eager,
    dynamic_loader,
    mapped_column,
    object_mapper,
    relationship,
    synonym,
    validates,
)
from sqlalchemy.orm.attributes import NEVER_SET
from sqlalchemy.orm.collections import attribute_mapped_collection
from sqlalchemy.orm.exc import NoResultFound
from sqlalchemy.sql import and_, case, func, not_, or_, select, true, update

from bkr.common.helpers import ensure_binary, ensure_text, utcnow
from bkr.server import config, identity, mail, metrics
from bkr.server.bexceptions import (
    BX,
    InsufficientSystemPermissions,
    StaleCommandStatusException,
    StaleSystemUserException,
)
from bkr.server.config import get
from bkr.server.database import query_with_lockmode, session
from bkr.server.installopts import InstallOptions
from bkr.server.util import convert_db_lookup_error, is_valid_fqdn, url

from .activity import Activity, ActivityMixin
from .base import DeclarativeMappedObject
from .distrolibrary import (
    Arch,
    Distro,
    DistroTree,
    KernelType,
    LabControllerDistroTree,
    OSMajor,
    OSVersion,
    install_options_for_distro,
)
from .identity import Group, User
from .lab import LabController
from .types import (
    CommandStatus,
    ImageType,
    ReleaseAction,
    SystemPermission,
    SystemSchedulerStatus,
    SystemStatus,
    SystemType,
    TaskStatus,
)

if TYPE_CHECKING:
    from .scheduler import Recipe

log = logging.getLogger(__name__)

xmldoc = xml.dom.minidom.Document()


class SystemActivity(Activity):
    __tablename__ = "system_activity"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, ForeignKey("activity.id"), primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id"), nullable=False, index=True
    )
    object_id = synonym("system_id")
    object = relationship("System", back_populates="activity")
    __mapper_args__ = {"polymorphic_identity": "system_activity"}

    def object_name(self):
        return "System: %s" % self.object.fqdn

    def __json__(self):
        result = super().__json__()
        result["system"] = {"fqdn": self.object.fqdn}
        return result


class Command(DeclarativeMappedObject):
    __tablename__ = "command_queue"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tg_user.user_id"), index=True)
    user = relationship("User")
    service: Mapped[str] = mapped_column(Unicode(100), nullable=False, index=True)
    queue_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, index=True
    )
    # Note that commands from < 24.0 will have NULL for start_time and finish_time
    start_time: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    finish_time: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    system = relationship("System", back_populates="command_queue")
    action: Mapped[str] = mapped_column(Unicode(40), nullable=False, index=True)
    status: Mapped[CommandStatus] = mapped_column(
        "status", CommandStatus.db_type(), nullable=False, index=True
    )
    delay_until: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    quiescent_period: Mapped[int | None] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Unicode(4000))
    # If this command was triggered as part of an installation, it will be
    # referenced here. Note that commands can also be manually triggered by
    # a user outside of any installation, so this is optional.
    installation_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("installation.id", name="command_queue_installation_id_fk")
    )
    installation = relationship("Installation", back_populates="commands")

    @classmethod
    def get_queue_stats(cls, query):
        """
        Returns a dict of (status -> count) for all unfinished commands
        in the given query.
        """
        active_statuses = [s for s in CommandStatus if not s.finished]
        query = (
            query.filter(cls.status.in_(active_statuses))
            .group_by(cls.status)
            .with_entities(cls.status, func.count(cls.id))
        )
        result = dict((status.name, 0) for status in active_statuses)
        result.update((status.name, count) for status, count in query)
        return result

    @classmethod
    def get_queue_stats_by_group(cls, grouping, query):
        """
        Returns a nested dict of (group value -> (status -> count)) for all
        unfinished commands in the given query, grouped by the given column.
        """
        active_statuses = [s for s in CommandStatus if not s.finished]
        query = (
            query.filter(cls.status.in_(active_statuses))
            .group_by(grouping, cls.status)
            .with_entities(grouping, cls.status, func.count(cls.id))
        )

        def init_group_stats():
            return dict((status.name, 0) for status in active_statuses)

        result = defaultdict(init_group_stats)
        for group, status, count in query:
            result[group][status.name] = count
        return result

    def __json__(self):
        return {
            "id": self.id,
            "submitted": self.queue_time,
            "start_time": self.start_time,
            "finish_time": self.finish_time,
            "user": self.user,
            "service": self.service,
            "action": self.action,
            "message": self.error_message,
            "status": str(self.status),
        }

    @hybrid_property
    def finished(self):
        return self.status.finished

    @finished.inplace.expression
    @classmethod
    def _finished_expression(cls):
        return cls.status.in_([s for s in CommandStatus if s.finished])

    def change_status(self, new_status):
        current_status = self.status
        updated = session.connection().execute(
            update(Command)
            .where(Command.id == self.id, Command.status == current_status)
            .values(status=new_status)
        )
        if updated.rowcount != 1:
            raise StaleCommandStatusException(
                "Status for command %s updated in another transaction" % self.id
            )
        self.status = new_status
        # update timestamps
        if self.status == CommandStatus.running:
            self.start_time = utcnow()
        if self.status in [CommandStatus.completed, CommandStatus.failed]:
            self.finish_time = utcnow()
        # update metrics counters if command has finished
        if self.status.finished:
            categories = ["all"]
            if self.system.lab_controller:
                categories.append("by_lab.%s" % self.system.lab_controller.fqdn.replace(".", "_"))
            if self.system.power and self.system.power.power_type:
                categories.append("by_power_type.%s" % self.system.power.power_type.name)
            categories.extend("by_arch.%s" % arch.arch for arch in self.system.arch)
            for category in categories:
                metrics.increment("counters.system_commands_%s.%s" % (self.status.name, category))

    def log_to_system_history(self):
        self.system.record_activity(
            user=self.user,
            service=self.service,
            action=self.action,
            field="Power",
            old="",
            new=(self.error_message and "%s: %s" % (self.status, self.error_message))
            or str(self.status),
        )

    def abort(self, msg=None):
        log.error("Command %s aborted: %s", self.id, msg)
        self.status = CommandStatus.aborted
        self.error_message = msg
        if self.installation and self.installation.recipe:
            self.installation.recipe.abort("Command %s aborted: %s" % (self.id, msg))
        self.log_to_system_history()


class Reservation(DeclarativeMappedObject):
    if TYPE_CHECKING:
        recipe: Mapped["Recipe | None"]

    __tablename__ = "reservation"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    system_id: Mapped[int] = mapped_column(Integer, ForeignKey("system.id"), nullable=False)
    system = relationship("System", back_populates="reservations")
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("tg_user.user_id"), nullable=False)
    start_time: Mapped[datetime] = mapped_column(
        DateTime, index=True, nullable=False, default=utcnow
    )
    finish_time: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    # type = 'manual' or 'recipe'
    # XXX Use Enum types
    type: Mapped[str] = mapped_column(Unicode(30), index=True, nullable=False)
    user = relationship(User, back_populates="reservations")

    def __json__(self):
        return {
            "type": self.type,
            "user": self.user,
            "start_time": self.start_time,
            "finish_time": self.finish_time,
            "recipe_id": self.recipe.id if self.recipe else None,
        }


# this only really exists to make reporting efficient
class SystemStatusDuration(DeclarativeMappedObject):
    __tablename__ = "system_status_duration"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    system_id: Mapped[int] = mapped_column(Integer, ForeignKey("system.id"), nullable=False)
    system = relationship("System", back_populates="status_durations")
    status: Mapped[SystemStatus] = mapped_column(SystemStatus.db_type(), nullable=False)
    start_time: Mapped[datetime] = mapped_column(
        DateTime, index=True, nullable=False, default=utcnow
    )
    finish_time: Mapped[datetime | None] = mapped_column(DateTime, index=True)


system_device_map = Table(
    "system_device_map",
    DeclarativeMappedObject.metadata,
    Column(
        "system_id",
        Integer,
        ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
    Column("device_id", Integer, ForeignKey("device.id"), primary_key=True, index=True),
    mysql_engine="InnoDB",
)

system_arch_map = Table(
    "system_arch_map",
    DeclarativeMappedObject.metadata,
    Column(
        "system_id",
        Integer,
        ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
    Column("arch_id", Integer, ForeignKey("arch.id"), primary_key=True, index=True),
    mysql_engine="InnoDB",
)


class System(DeclarativeMappedObject, ActivityMixin):
    if TYPE_CHECKING:
        dyn_recipes: DynamicMapped["Recipe"]

    __tablename__ = "system"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    fqdn: Mapped[str] = mapped_column(Unicode(255), nullable=False, unique=True)
    serial: Mapped[str | None] = mapped_column(Unicode(1024))
    date_added: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    date_modified: Mapped[datetime | None] = mapped_column(DateTime)
    date_lastcheckin: Mapped[datetime | None] = mapped_column(DateTime)
    location: Mapped[str | None] = mapped_column(String(255))
    vendor: Mapped[str | None] = mapped_column(Unicode(255))
    model: Mapped[str | None] = mapped_column(Unicode(255))
    lender: Mapped[str | None] = mapped_column(Unicode(255))
    owner_id: Mapped[int] = mapped_column(Integer, ForeignKey("tg_user.user_id"), nullable=False)
    owner = relationship(User, primaryjoin=owner_id == User.user_id)
    user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tg_user.user_id"))
    user = relationship(User, primaryjoin=user_id == User.user_id)
    type: Mapped[SystemType] = mapped_column(SystemType.db_type(), nullable=False)
    scheduler_status: Mapped[SystemSchedulerStatus] = mapped_column(
        SystemSchedulerStatus.db_type(), nullable=False, default=SystemSchedulerStatus.idle
    )
    status: Mapped[SystemStatus] = mapped_column(SystemStatus.db_type(), nullable=False)
    status_reason: Mapped[str | None] = mapped_column(Unicode(4000))
    memory: Mapped[int | None] = mapped_column(Integer)
    checksum: Mapped[str | None] = mapped_column(String(32))
    lab_controller_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("lab_controller.id"))
    lab_controller = relationship(LabController, back_populates="systems")
    mac_address: Mapped[str | None] = mapped_column(String(18))
    loan_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tg_user.user_id"))
    loaned = relationship(User, primaryjoin=loan_id == User.user_id)
    loan_comment: Mapped[str | None] = mapped_column(Unicode(1000))
    release_action: Mapped[ReleaseAction] = mapped_column(
        ReleaseAction.db_type(), default=ReleaseAction.power_off, nullable=False
    )
    reprovision_distro_tree_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("distro_tree.id")
    )
    reprovision_distro_tree = relationship(DistroTree)
    hypervisor_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("hypervisor.id"))
    hypervisor = relationship("Hypervisor")
    kernel_type_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("kernel_type.id"),
        default=select(KernelType.id)
        .where(KernelType.kernel_type == "default")
        .limit(1)
        .correlate(None),
        nullable=False,
    )
    kernel_type = relationship("KernelType")
    devices = relationship("Device", secondary=system_device_map, back_populates="systems")
    disks = relationship("Disk", back_populates="system", cascade="all, delete, delete-orphan")
    arch = relationship(
        Arch, order_by=[Arch.arch], secondary=system_arch_map, back_populates="systems"
    )
    labinfo = relationship(
        "LabInfo", uselist=False, back_populates="system", cascade="all, delete, delete-orphan"
    )
    cpu = relationship(
        "Cpu", uselist=False, back_populates="system", cascade="all, delete, delete-orphan"
    )
    numa = relationship(
        "Numa", uselist=False, back_populates="system", cascade="all, delete, delete-orphan"
    )
    power = relationship(
        "Power", uselist=False, back_populates="system", cascade="all, delete, delete-orphan"
    )
    excluded_osmajor = relationship(
        "ExcludeOSMajor", back_populates="system", cascade="all, delete, delete-orphan"
    )
    excluded_osversion = relationship(
        "ExcludeOSVersion", back_populates="system", cascade="all, delete, delete-orphan"
    )
    provisions = relationship(
        "Provision",
        back_populates="system",
        cascade="all, delete, delete-orphan",
        collection_class=attribute_mapped_collection("arch"),
    )
    pools = relationship("SystemPool", secondary="system_pool_map", back_populates="systems")
    key_values_int = relationship(
        "Key_Value_Int", back_populates="system", cascade="all, delete, delete-orphan"
    )
    key_values_string = relationship(
        "Key_Value_String", back_populates="system", cascade="all, delete, delete-orphan"
    )
    activity = relationship(
        SystemActivity,
        back_populates="object",
        cascade="all, delete",
        order_by=[SystemActivity.__table__.c.id.desc()],
    )
    dyn_activity = dynamic_loader(
        SystemActivity, order_by=[SystemActivity.__table__.c.id.desc()], overlaps="activity,object"
    )
    command_queue = relationship(
        Command,
        back_populates="system",
        cascade="all, delete, delete-orphan",
        order_by=[Command.queue_time.desc(), Command.id.desc()],
    )
    dyn_command_queue = dynamic_loader(
        Command,
        order_by=[Command.queue_time.desc(), Command.id.desc()],
        overlaps="command_queue,system",
    )
    _system_ccs = relationship(
        "SystemCc", back_populates="system", cascade="all, delete, delete-orphan"
    )
    reservations = relationship(
        Reservation, back_populates="system", order_by=[Reservation.start_time.desc()]
    )
    dyn_reservations = dynamic_loader(Reservation, overlaps="reservations,system")
    open_reservation = relationship(
        Reservation,
        uselist=False,
        viewonly=True,
        primaryjoin=and_(id == Reservation.system_id, Reservation.finish_time == None),
    )
    installations = relationship(
        "Installation", back_populates="system", order_by="[Installation.created.desc()]"
    )
    status_durations = relationship(
        SystemStatusDuration,
        back_populates="system",
        cascade="all, delete, delete-orphan",
        order_by=[SystemStatusDuration.start_time.desc(), SystemStatusDuration.id.desc()],
    )
    dyn_status_durations = dynamic_loader(SystemStatusDuration, overlaps="status_durations,system")
    notes = relationship(
        "Note",
        back_populates="system",
        cascade="all, delete, delete-orphan",
        order_by="Note.created.desc()",
    )
    queued_recipes = relationship("Recipe", back_populates="systems", secondary="system_recipe_map")
    dyn_queued_recipes = dynamic_loader(
        "Recipe", secondary="system_recipe_map", overlaps="queued_recipes,systems,dyn_systems"
    )

    custom_access_policy_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("system_access_policy.id", name="custom_access_policy_id_fk")
    )
    custom_access_policy = relationship(
        "SystemAccessPolicy",
        uselist=False,
        back_populates="system",
        cascade="all, delete",
        foreign_keys=[custom_access_policy_id],
    )
    active_access_policy_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("system_access_policy.id", name="active_access_policy_id_fk")
    )
    active_access_policy = relationship(
        "SystemAccessPolicy", uselist=False, foreign_keys=[active_access_policy_id]
    )
    activity_type = SystemActivity
    hardware_scan_recipes = relationship(
        "Recipe", secondary="system_hardware_scan_recipe_map", lazy="dynamic"
    )

    def __init__(
        self,
        fqdn,
        status=SystemStatus.broken,
        contact=None,
        location=None,
        model=None,
        type=SystemType.machine,
        serial=None,
        vendor=None,
        owner=None,
        lab_controller=None,
        lender=None,
        hypervisor=None,
        loaned=None,
        memory=None,
        kernel_type=None,
        cpu=None,
    ):

        # Ensure the fqdn is valid
        self.fqdn = fqdn

        super().__init__()
        # Ensure lab controller is set first to make the validator happy upon
        # object construction
        self.lab_controller = lab_controller
        self.status = status
        self.contact = contact
        self.location = location
        self.model = model
        self.type = type
        self.serial = serial
        self.vendor = vendor
        self.owner = owner
        self.lender = lender
        self.hypervisor = hypervisor
        self.loaned = loaned
        self.memory = memory
        self.kernel_type = kernel_type
        self.cpu = cpu

    @validates("fqdn")
    def validate_fqdn(self, key, fqdn):
        if not fqdn:
            raise ValueError("System must have an associated FQDN")
        if not is_valid_fqdn(fqdn):
            raise ValueError("Invalid FQDN for system: %s" % fqdn)

        return fqdn

    @validates("status_reason")
    def validate_status_reason(self, key, value):
        if value is None:
            return value
        if not self.status.bad:
            raise ValueError("Cannot set status reason when status is %s" % self.status)
        max_length = object_mapper(self).columns[key].type.length
        if len(value) > max_length:
            raise ValueError("System condition report is longer than %s characters" % max_length)
        return value

    @validates("status", "lab_controller", "lab_controller_id")
    def validate_status(self, key, value):
        if key == "status" and value == SystemStatus.automated and not self.lab_controller:
            raise ValueError(
                "System status cannot be Automated without an associated Lab Controller"
            )
        if (
            key == "lab_controller" and value is None and self.status == SystemStatus.automated
        ) or (
            key == "lab_controller_id" and value is None and self.status == SystemStatus.automated
        ):
            raise ValueError(
                "System cannot be removed from its Lab Controller when status is Automated"
            )
        return value

    def to_xml(self, clone=False):
        """Return xml describing this system"""
        fields = dict(
            hostname="fqdn",
            system_type="type",
        )

        host_requires = xmldoc.createElement("hostRequires")
        xmland = xmldoc.createElement("and")
        for key in fields.keys():
            require = xmldoc.createElement(key)
            require.setAttribute("op", "=")
            value = getattr(self, fields[key], None) or ""
            require.setAttribute("value", str(value))
            xmland.appendChild(require)
        host_requires.appendChild(xmland)
        return host_requires

    def find_current_hardware_scan_recipe(self):
        in_progress_states = [s for s in TaskStatus if not s.finished]
        from . import Recipe

        current_scan = self.hardware_scan_recipes.filter(
            Recipe.status.in_(in_progress_states)
        ).first()
        return current_scan

    def __json__(self):
        # Delayed import to avoid circular dependency
        from . import Recipe

        data = {
            "id": self.id,
            "fqdn": self.fqdn,
            "lab_controller_id": None,
            "possible_lab_controllers": LabController.query.filter(
                LabController.removed == None
            ).all(),
            "possible_osmajors": [],
            "owner": self.owner,
            "notify_cc": list(self.cc),
            "status": self.status,
            "possible_statuses": list(SystemStatus),
            "status_reason": self.status_reason,
            "type": self.type,
            "possible_types": list(SystemType),
            "arches": self.arch,
            "possible_arches": Arch.query.all(),
            "kernel_type": self.kernel_type,
            "possible_kernel_types": KernelType.query.all(),
            "location": self.location,
            "lender": self.lender,
            "release_action": self.release_action,
            "possible_release_actions": list(ReleaseAction),
            "reprovision_distro_tree": self.reprovision_distro_tree,
            # The actual power settings are not included here because they must
            # not be exposed to unprivileged users.
            "has_power": bool(self.power) and bool(self.power.power_type),
            "has_console": False,  # IMPLEMENTME
            "created_date": self.date_added,
            "hardware_scan_date": self.date_lastcheckin,
            "hypervisor": self.hypervisor,
            "possible_hypervisors": Hypervisor.query.all(),
            "model": self.model,
            "vendor": self.vendor,
            "serial_number": self.serial,
            "mac_address": self.mac_address,
            "memory": self.memory,
            "numa_nodes": None,
            "cpu_model_name": None,
            "disk_space": None,
            "disk_count": None,
            "queue_size": None,
            "pools": [pool.name for pool in self.pools],
            "disks": self.disks,
            "notes": self.notes,
        }
        in_progress_scan = self.find_current_hardware_scan_recipe()
        if in_progress_scan:
            # Using a cut-down representation of the recipe to avoid a circular
            # reference from recipe back to the system.
            data["in_progress_scan"] = {
                "recipe_id": in_progress_scan.id,
                "status": in_progress_scan.status,
                "job_id": in_progress_scan.recipeset.job.t_id,
            }
        else:
            data["in_progress_scan"] = None
        if self.active_access_policy.system_pool:
            data["active_access_policy"] = {
                "type": "pool",
                "pool_name": self.active_access_policy.system_pool.name,
            }
        else:
            data["active_access_policy"] = {"type": "custom"}
        if self.lab_controller:
            data["lab_controller_id"] = self.lab_controller.id
            data["possible_osmajors"] = [
                osmajor.osmajor
                for osmajor in OSMajor.ordered_by_osmajor(OSMajor.in_lab(self.lab_controller))
            ]
        if identity.current.user and self.can_view_power(identity.current.user):
            if self.power:
                data.update(self.power.__json__())
            else:
                data.update(Power.empty_json())
        if self.numa:
            data.update(
                {
                    "numa_nodes": self.numa.nodes,
                }
            )
        if self.cpu:
            data.update(
                {
                    "cpu_model_name": self.cpu.model_name,
                    "cpu_vendor": self.cpu.vendor,
                    "cpu_model": self.cpu.model,
                    "cpu_family": self.cpu.family,
                    "cpu_flags": [f.flag for f in self.cpu.flags],
                    "cpu_stepping": self.cpu.stepping,
                    "cpu_speed": self.cpu.speed,
                    "cpu_processors": self.cpu.processors,
                    "cpu_cores": self.cpu.cores,
                    "cpu_sockets": self.cpu.sockets,
                    "cpu_hyper": self.cpu.hyper,
                }
            )
        if self.disks:
            data["disk_space"] = sum(disk.size for disk in self.disks)
            data["disk_count"] = len(self.disks)
        if self.status == SystemStatus.automated:
            data["queue_size"] = (
                Recipe.query.filter(Recipe.status == TaskStatus.queued)
                .filter(Recipe.systems.contains(self))
                .count()
            )
        # XXX replace with actual recipe data
        recipes = self.dyn_recipes.filter(Recipe.finish_time >= utcnow() - timedelta(days=7))
        data["recipes_run_past_week"] = recipes.count()
        data["recipes_aborted_past_week"] = recipes.filter(
            Recipe.status == TaskStatus.aborted
        ).count()
        # XXX replace with actual status duration data?
        data["status_since"] = self.status_durations[0].start_time
        if self.open_reservation:
            data["current_reservation"] = self.open_reservation
        else:
            data["current_reservation"] = None
        data["previous_reservation"] = (
            self.dyn_reservations.filter(Reservation.finish_time != None)
            .order_by(Reservation.finish_time.desc())
            .first()
        )
        if self.loaned is not None:
            data["current_loan"] = self.get_loan_details()
        else:
            data["current_loan"] = None
        if self.custom_access_policy:
            data["access_policy"] = self.custom_access_policy
        else:
            data["access_policy"] = SystemAccessPolicy.empty_json()
        # XXX replace with actual access policy data?
        data["can_remove_from_pool"] = {}
        if identity.current.user:
            u = identity.current.user
            data["can_change_fqdn"] = self.can_edit(u)
            data["can_add_to_pool"] = self.can_edit(u)
            for pool in self.pools:
                data["can_remove_from_pool"][pool.name] = pool.can_edit(u) or self.can_edit(u)
            data["can_change_owner"] = self.can_change_owner(u)
            data["can_edit_policy"] = self.can_edit_policy(u)
            data["can_change_notify_cc"] = self.can_edit(u)
            data["can_change_status"] = self.can_edit(u)
            data["can_change_type"] = self.can_edit(u)
            data["can_change_hardware"] = self.can_edit(u)
            data["can_change_power"] = self.can_edit(u)
            data["can_change_notes"] = self.can_edit(u)
            data["can_view_power"] = self.can_view_power(u)
            data["can_power"] = self.can_power(u)
            data["can_configure_netboot"] = self.can_configure_netboot(u)
            data["can_take"] = self.is_free(u) and self.can_reserve_manually(u)
            data["can_return"] = (
                self.open_reservation is not None
                and self.open_reservation.type != "recipe"
                and self.can_unreserve(u)
            )
            data["can_borrow"] = self.loaned is not u and self.can_borrow(u)
            data["can_lend"] = self.can_lend(u)
            data["can_return_loan"] = self.loaned is not None and self.can_return_loan(u)
            data["can_reserve"] = self.can_reserve(u)
        else:
            data["can_change_fqdn"] = False
            data["can_add_to_pool"] = False
            data["can_remove_from_pool"] = {pool.name: False for pool in self.pools}
            data["can_change_owner"] = False
            data["can_edit_policy"] = False
            data["can_change_notify_cc"] = False
            data["can_change_status"] = False
            data["can_change_type"] = False
            data["can_change_hardware"] = False
            data["can_change_power"] = False
            data["can_change_notes"] = False
            data["can_view_power"] = False
            data["can_power"] = False
            data["can_configure_netboot"] = False
            data["can_take"] = False
            data["can_return"] = False
            data["can_borrow"] = False
            data["can_lend"] = False
            data["can_return_loan"] = False
            data["can_reserve"] = False
        return data

    @classmethod
    def all(cls, user):
        """
        Returns a query of systems which the given user is allowed to see.
        If user is None, only includes systems which anonymous users are
        allowed to see.
        """
        if user is None:
            clause = cls.visible_to_anonymous
        else:
            clause = cls.visible_to_user(user)
        return (
            cls.query.outerjoin(System.lab_controller)
            .outerjoin(System.active_access_policy)
            .filter(clause)
        )

    @hybrid_method
    def visible_to_user(self, user):
        if user.is_admin() or user.has_permission("secret_visible"):
            return True
        return (
            (
                self.custom_access_policy
                and self.active_access_policy.grants(user, SystemPermission.view)
            )
            or self.owner == user
            or self.loaned == user
            or self.user == user
        )

    @visible_to_user.expression
    def visible_to_user(cls, user):
        if user.is_admin() or user.has_permission("secret_visible"):
            return true()
        return or_(
            SystemAccessPolicy.grants(user, SystemPermission.view),
            cls.owner == user,
            cls.loaned == user,
            cls.user == user,
        )

    @hybrid_property
    def diskspace(self):
        return sum(disk.size for disk in self.disks)

    @diskspace.expression
    def diskspace(cls):
        return select(func.sum(Disk.size)).where(Disk.system_id == cls.id).label("diskspace")

    @hybrid_property
    def diskcount(self):
        return len(self.disks)

    @diskcount.expression
    def diskcount(cls):
        return select(func.count(Disk.id)).where(Disk.system_id == cls.id).label("diskcount")

    @hybrid_property
    def visible_to_anonymous(self):
        return self.active_access_policy and self.active_access_policy.grants_everybody(
            SystemPermission.view
        )

    @visible_to_anonymous.expression
    def visible_to_anonymous(cls):
        return SystemAccessPolicy.grants_everybody(SystemPermission.view)

    @hybrid_property
    def visible_to_current_user(self):
        if identity.current.anonymous:
            return self.visible_to_anonymous
        return self.visible_to_user(identity.current.user)

    @hybrid_method
    def compatible_with_distro_tree(self, arch, osmajor, osminor=None):
        """
        Hybrid method matching only systems which are compatible
        with a particular distro.

        The *osminor* argument is optional, if not given then this only matches
        systems which are compatible with *every* minor version of the distro.
        In other words, systems having no exclusions for any minor version.
        """
        if arch not in self.arch:
            return False
        if any(e.osmajor.osmajor == osmajor and e.arch == arch for e in self.excluded_osmajor):
            return False
        if osminor is None:
            # Only match if no osminors are excluded
            if any(
                e.osversion.osmajor.osmajor == osmajor and e.arch == arch
                for e in self.excluded_osversion
            ):
                return False
        elif any(
            e.osversion.osmajor.osmajor == osmajor
            and e.osversion.osminor == osminor
            and e.arch == arch
            for e in self.excluded_osversion
        ):
            return False
        return True

    @compatible_with_distro_tree.inplace.expression
    @classmethod
    def _compatible_with_distro_tree_expression(cls, arch, osmajor, osminor=None):
        clauses = []
        clauses.append(cls.arch.contains(arch))
        clauses.append(
            not_(
                cls.excluded_osmajor.any(
                    and_(
                        ExcludeOSMajor.osmajor,
                        OSMajor.osmajor == osmajor,
                        ExcludeOSMajor.arch == arch,
                    )
                )
            )
        )
        if osminor is None:
            # Only match if no osminors are excluded
            clauses.append(
                not_(
                    cls.excluded_osversion.any(
                        and_(
                            ExcludeOSVersion.osversion,
                            OSVersion.osmajor,
                            OSMajor.osmajor == osmajor,
                            ExcludeOSVersion.arch == arch,
                        )
                    )
                )
            )
        else:
            clauses.append(
                not_(
                    cls.excluded_osversion.any(
                        and_(
                            ExcludeOSVersion.osversion,
                            OSVersion.osmajor,
                            OSMajor.osmajor == osmajor,
                            OSVersion.osminor == osminor,
                            ExcludeOSVersion.arch == arch,
                        )
                    )
                )
            )
        return and_(*clauses)

    @hybrid_method
    def in_lab_with_distro_tree(self, distro_tree):
        return (
            self.lab_controller is not None
            and distro_tree.url_in_lab(self.lab_controller) is not None
        )

    @in_lab_with_distro_tree.expression
    def in_lab_with_distro_tree(self, distro_tree):
        # we assume System.lab_controller was joined, System.all() does that
        return LabController._distro_trees.any(LabControllerDistroTree.distro_tree == distro_tree)

    @classmethod
    def scheduler_ordering(cls, user, query):
        # Order by:
        #   System Owner
        #   System pools
        #   Single procesor bare metal system
        return query.outerjoin(System.cpu).order_by(
            case(
                (System.owner == user, 1),
                (and_(System.owner != user, System.pools != None), 2),
                else_=3,
            ),
            and_(System.hypervisor == None, Cpu.processors == 1),
        )

    @classmethod
    def by_fqdn(cls, fqdn, user):
        """
        A class method that can be used to search systems
        based on the fqdn since it is unique.
        """
        with convert_db_lookup_error("System %s does not exist" % fqdn):
            return System.all(user).filter(System.fqdn == fqdn).one()

    @classmethod
    def list_by_fqdn(cls, fqdn, user):
        """
        A class method that can be used to search systems
        based on the fqdn since it is unique.
        """
        return System.all(user).filter(System.fqdn.like("%%%s%%" % fqdn))

    def has_manual_reservation(self, user):
        """Does the specified user currently have a manual reservation?"""
        reservation = self.open_reservation
        return reservation and reservation.type == "manual" and user and self.user == user

    def unreserve_manually_reserved(self, service):
        open_reservation = self.open_reservation
        if not open_reservation:
            raise BX("System %s is not currently reserved" % self.fqdn)
        reservation_type = open_reservation.type
        if reservation_type == "recipe":
            recipe_id = open_reservation.recipe.id
            raise BX("Currently running R:%s" % recipe_id)
        self.unreserve(service=service, reservation=open_reservation)
        return open_reservation

    def install_options(self, arch, osmajor, osminor):
        """
        Yields install options based on distro selected.
        Inherit options from Arch -> Family -> Update
        """
        try:
            osmajor = OSMajor.by_name(osmajor)
        except NoResultFound:
            osmajor = None
        try:
            osversion = OSVersion.by_name(osmajor, osminor)
        except NoResultFound:
            osversion = None

        if arch in self.provisions:
            pa = self.provisions[arch]
            yield InstallOptions.from_strings(pa.ks_meta, pa.kernel_options, pa.kernel_options_post)
            if osmajor in pa.provision_families:
                pf = pa.provision_families[osmajor]
                yield InstallOptions.from_strings(
                    pf.ks_meta, pf.kernel_options, pf.kernel_options_post
                )
                if osversion in pf.provision_family_updates:
                    pfu = pf.provision_family_updates[osversion]
                    yield InstallOptions.from_strings(
                        pfu.ks_meta, pfu.kernel_options, pfu.kernel_options_post
                    )

    def manual_provision_install_options(self, distro_tree):
        """
        Manual as in, not a recipe.
        """
        sources = []
        sources.append(
            install_options_for_distro(
                distro_tree.distro.osversion.osmajor.osmajor,
                distro_tree.distro.osversion.osminor,
                distro_tree.variant,
                distro_tree.arch,
            )
        )
        sources.append(distro_tree.install_options())
        sources.extend(
            self.install_options(
                arch=distro_tree.arch,
                osmajor=distro_tree.distro.osversion.osmajor.osmajor,
                osminor=distro_tree.distro.osversion.osminor,
            )
        )
        return InstallOptions.reduce(sources)

    @property
    def has_efi(self):
        """
        Only relevant for x86 systems. Returns True if the system has EFI
        firmware, False if the system has BIOS-compatible firmware (or EFI
        firmware running in BIOS-compatible mode, which is effectively the same
        thing from software's point of view).

        When no information is available we return False by default, since
        BIOS-based systems are currently much more common.
        """
        # Currently we just examine NETBOOT_METHOD which is a hack,
        # this bug is about doing something better:
        # https://bugzilla.redhat.com/show_bug.cgi?id=1112439
        return any(
            kv.key.key_name == "NETBOOT_METHOD"
            and (kv.key_value == "efigrub" or kv.key_value == "grub2")
            for kv in self.key_values_string
        )

    @hybrid_method
    def is_free(self, user):
        self._ensure_user_is_authenticated(user)
        return (
            self.user is None
            and (self.loaned is None or self.loaned == user)
            and (self.lab_controller is None or not self.lab_controller.disabled)
        )

    @is_free.expression
    def is_free(cls, user):
        cls._ensure_user_is_authenticated(user)
        return and_(
            cls.user == None,
            or_(cls.loaned == None, cls.loaned == user),
            or_(LabController.disabled == None, LabController.disabled == False),
        )

    @staticmethod
    def _ensure_user_is_authenticated(user):
        if user is None:
            raise RuntimeError("Cannot check permissions for an unauthenticated user.")

    def can_change_owner(self, user):
        """
        Does the given user have permission to change the owner of this system?
        """
        # At least for now, any user that can edit the access policy can
        # also change the system owner (this matches the powers previously
        # granted to "admin" groups for a system)
        return self.can_edit_policy(user)

    def can_edit_policy(self, user):
        """
        Does the given user have permission to edit this system's access policy?
        """
        self._ensure_user_is_authenticated(user)
        if self.owner == user:
            return True
        if user.is_admin():
            return True
        if self.active_access_policy and self.active_access_policy.grants(
            user, SystemPermission.edit_policy
        ):
            return True
        return False

    @hybrid_method
    def can_edit(self, user):
        """
        Does the given user have permission to edit details (inventory info,
        power config, etc) of this system?
        """
        self._ensure_user_is_authenticated(user)
        if self.owner == user:
            return True
        if user.is_admin():
            return True
        if self.active_access_policy and self.active_access_policy.grants(
            user, SystemPermission.edit_system
        ):
            return True
        return False

    @can_edit.expression
    def can_edit(cls, user):
        cls._ensure_user_is_authenticated(user)
        if user.is_admin():
            return true()
        return or_(SystemAccessPolicy.grants(user, SystemPermission.edit_system), cls.owner == user)

    @hybrid_method
    def can_view_power(self, user):
        """
        Does the given user have permission to view power settings for this
        system?
        """
        self._ensure_user_is_authenticated(user)
        if self.owner == user:
            return True
        if user.is_admin():
            return True
        if (
            self.active_access_policy
            and self.active_access_policy.grants(user, SystemPermission.edit_system)
        ) or self.active_access_policy.grants(user, SystemPermission.view_power):
            return True
        return False

    @can_view_power.expression
    def can_view_power(cls, user):
        cls._ensure_user_is_authenticated(user)
        if user.is_admin():
            return true()
        return or_(
            SystemAccessPolicy.grants(user, SystemPermission.edit_system),
            SystemAccessPolicy.grants(user, SystemPermission.view_power),
            cls.owner == user,
        )

    def can_lend(self, user):
        """
        Does the given user have permission to loan this system to another user?
        """
        self._ensure_user_is_authenticated(user)
        # System owner is always a loan admin
        if self.owner == user:
            return True
        # Beaker instance admins are loan admins for every system
        if user.is_admin():
            return True
        # Anyone else needs the "loan_any" permission
        if self.active_access_policy and self.active_access_policy.grants(
            user, SystemPermission.loan_any
        ):
            return True
        return False

    def can_borrow(self, user):
        """
        Does the given user have permission to loan this system to themselves?
        """
        self._ensure_user_is_authenticated(user)
        # Loan admins can always loan to themselves
        if self.can_lend(user):
            return True
        # "loan_self" only lets you take an unloaned system and update the
        # details on a loan already granted to you
        if (
            (not self.loaned or self.loaned == user)
            and self.active_access_policy
            and self.active_access_policy.grants(user, SystemPermission.loan_self)
        ):
            return True
        return False

    def can_return_loan(self, user):
        """
        Does the given user have permission to cancel the current loan for this
        system?
        """
        self._ensure_user_is_authenticated(user)
        # Users can always return their own loans
        if self.loaned and self.loaned == user:
            return True
        # Loan admins can return anyone's loan
        return self.can_lend(user)

    @hybrid_method
    def can_reserve(self, user):
        """
        Does the given user have permission to reserve this system?

        Note that if is_free() returns False, the user may still not be able
        to reserve it *right now*.
        """
        self._ensure_user_is_authenticated(user)
        # System owner can always reserve the system
        if self.owner == user:
            return True
        # Loans grant the ability to reserve the system
        if self.loaned and self.loaned == user:
            return True
        # Anyone else needs the "reserve" permission
        if self.active_access_policy and self.active_access_policy.grants(
            user, SystemPermission.reserve
        ):
            return True
        # Beaker admins can effectively reserve any system, but need to
        # grant themselves the appropriate permissions first (or loan the
        # system to themselves)
        return False

    @can_reserve.expression
    def can_reserve(cls, user):
        cls._ensure_user_is_authenticated(user)
        return or_(
            SystemAccessPolicy.grants(user, SystemPermission.reserve),
            cls.owner == user,
            cls.loaned == user,
        )

    def can_reserve_manually(self, user):
        """
        Does the given user have permission to manually reserve this system?
        """
        self._ensure_user_is_authenticated(user)
        # Manual reservations are permitted only for systems that are
        # either not automated or are currently loaned to this user
        if self.status == SystemStatus.manual or (self.loaned and self.loaned == user):
            return self.can_reserve(user)
        return False

    def can_unreserve(self, user):
        """
        Does the given user have permission to return the current reservation
        on this system?
        """
        self._ensure_user_is_authenticated(user)
        # Users can always return their own reservations
        if self.user and self.user == user:
            return True
        # Loan admins can return anyone's reservation
        return self.can_lend(user)

    def can_power(self, user):
        """
        Does the given user have permission to run power/netboot commands on
        this system?
        The 'configure_netboot' command is treated specially, check the
        can_configure_netboot method for that instead.
        """
        self._ensure_user_is_authenticated(user)
        if self.can_configure_netboot(user):
            return True
        # Lab controllers can power any system, to implement the
        # power() XMLRPC method for rhts-power
        if user.in_group(["lab_controller"]):
            return True
        # Anyone else needs the "control_system" permission
        if self.active_access_policy and self.active_access_policy.grants(
            user, SystemPermission.control_system
        ):
            return True
        return False

    def can_configure_netboot(self, user):
        """
        Does the given user have permission to configure netboot (i.e. install
        a new operating system) for this system?
        We treat this separately from other power commands because it's even
        more destructive (will typically wipe all disks).
        """
        self._ensure_user_is_authenticated(user)
        # Current user can always control the system
        if self.user and self.user == user:
            return True
        # System owner can always control the system
        if self.owner == user:
            return True
        # Beaker admins can control any system
        if user.is_admin():
            return True
        return False

    def get_loan_details(self):
        """Returns details of the loan as a dict"""
        if not self.loaned:
            return {}
        return {
            "recipient": self.loaned.user_name,  # for compat only
            "recipient_user": self.loaned,
            "comment": self.loan_comment,
        }

    def grant_loan(self, recipient, comment, service):
        """Grants a loan to the designated user if permitted"""
        self.change_loan(recipient, comment, service)

    def return_loan(self, service):
        """Grants a loan to the designated user if permitted"""
        self.change_loan(None, None, service)

    def change_loan(self, user_name, comment=None, service="WEBUI"):
        """Changes the current system loan

        change_loan() updates the user a system is loaned to, by
        either adding a new loanee, changing the existing to another,
        or by removing the existing loanee. It also changes the comment
        associated with the loan.

        It checks all permissions that are needed and
        updates SystemActivity.

        Returns the name of the user now holding the loan (if any), otherwise
        returns the empty string.
        """
        loaning_to = user_name
        if loaning_to:
            user = User.by_user_name(loaning_to)
            if not user:
                # This is an error condition
                raise ValueError("user name %s is invalid" % loaning_to)
            if user.removed:
                raise ValueError("Cannot lend to deleted user %s" % user.user_name)
            if user == identity.current.user:
                if not self.can_borrow(identity.current.user):
                    msg = "%s cannot borrow this system" % user
                    raise InsufficientSystemPermissions(msg)
            elif not self.can_lend(identity.current.user):
                msg = "%s cannot lend this system to %s" % (identity.current.user, user)
                raise InsufficientSystemPermissions(msg)
        else:
            if not self.can_return_loan(identity.current.user):
                msg = "%s cannot return system loan" % identity.current.user
                raise InsufficientSystemPermissions(msg)
            user = None
            comment = None

        if user != self.loaned:
            self.record_activity(
                user=identity.current.user,
                service=service,
                action="Changed",
                field="Loaned To",
                old="%s" % self.loaned if self.loaned else "",
                new="%s" % user if user else "",
            )
            self.loaned = user
            mail.system_loan_notify(self, user, identity.current.user)

        if self.loan_comment != comment:
            self.record_activity(
                user=identity.current.user,
                service=service,
                action="Changed",
                field="Loan Comment",
                old="%s" % self.loan_comment if self.loan_comment else "",
                new="%s" % comment if comment else "",
            )
            self.loan_comment = comment

        return loaning_to if loaning_to else ""

    ALLOWED_ATTRS = ["vendor", "model", "memory"]  #: attributes which the inventory scripts may set
    PRESERVED_ATTRS = ["vendor", "model"]  #: attributes which should only be set when empty

    def get_update_method(self, obj_str):
        methods = dict(
            Cpu=self.updateCpu,
            Arch=self.updateArch,
            Devices=self.updateDevices,
            Numa=self.updateNuma,
            Hypervisor=self.updateHypervisor,
            Disk=self.updateDisk,
        )
        return methods[obj_str]

    def update_legacy(self, inventory):
        """
        Update Key/Value pairs for legacy RHTS
        """
        keys_to_update = set()
        new_int_kvs = set()
        new_string_kvs = set()
        for key_name, values in inventory.items():
            try:
                key = Key.by_name(key_name)
            except InvalidRequestError:
                continue
            keys_to_update.add(key)
            if not isinstance(values, list):
                values = [values]
            for value in values:
                if isinstance(value, bool):
                    # MySQL will int-ify these, so we do it here
                    # to make our comparisons accurate
                    value = int(value)
                if key.numeric:
                    new_int_kvs.add((key, int(value)))
                else:
                    new_string_kvs.add((key, str(value)))

        # Examine existing key-values to find what we already have, and what
        # needs to be removed
        for kv in list(self.key_values_int):
            if kv.key in keys_to_update:
                if (kv.key, kv.key_value) in new_int_kvs:
                    new_int_kvs.remove((kv.key, kv.key_value))
                else:
                    self.key_values_int.remove(kv)
                    self.record_activity(
                        user=identity.current.user,
                        service="XMLRPC",
                        action="Removed",
                        field="Key/Value",
                        old="%s/%s" % (kv.key.key_name, kv.key_value),
                        new=None,
                    )
        for kv in list(self.key_values_string):
            if kv.key in keys_to_update:
                if (kv.key, kv.key_value) in new_string_kvs:
                    new_string_kvs.remove((kv.key, kv.key_value))
                else:
                    self.key_values_string.remove(kv)
                    self.record_activity(
                        user=identity.current.user,
                        service="XMLRPC",
                        action="Removed",
                        field="Key/Value",
                        old="%s/%s" % (kv.key.key_name, kv.key_value),
                        new=None,
                    )

        # Now we can just add the new ones
        for key, value in new_int_kvs:
            self.key_values_int.append(Key_Value_Int(key, value))
            self.record_activity(
                user=identity.current.user,
                service="XMLRPC",
                action="Added",
                field="Key/Value",
                old=None,
                new="%s/%s" % (key.key_name, value),
            )
        for key, value in new_string_kvs:
            self.key_values_string.append(Key_Value_String(key, value))
            self.record_activity(
                user=identity.current.user,
                service="XMLRPC",
                action="Added",
                field="Key/Value",
                old=None,
                new="%s/%s" % (key.key_name, value),
            )

        self.date_modified = utcnow()
        return 0

    def update(self, inventory):
        """Update Inventory"""

        # Update last checkin even if we don't change anything.
        self.date_lastcheckin = utcnow()

        md5sum = md5(ensure_binary("%s" % inventory)).hexdigest()
        if self.checksum == md5sum:
            return 0
        self.record_activity(
            user=identity.current.user,
            service="XMLRPC",
            action="Changed",
            field="checksum",
            old=self.checksum,
            new=md5sum,
        )
        self.checksum = md5sum
        for key in inventory:
            if key in self.ALLOWED_ATTRS:
                if key in self.PRESERVED_ATTRS and getattr(self, key, None):
                    continue
                setattr(self, key, inventory[key])
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Changed",
                    field=key,
                    old=None,
                    new=inventory[key],
                )
            else:
                try:
                    method = self.get_update_method(key)
                except KeyError:
                    log.warning(
                        "Attempted to update unknown inventory property '%s' on %s"
                        % (key, self.fqdn)
                    )
                else:
                    method(inventory[key])
        self.date_modified = utcnow()
        return 0

    def updateHypervisor(self, hypervisor):
        if hypervisor:
            hvisor = Hypervisor.by_name(hypervisor)
        else:
            hvisor = None
        if self.hypervisor != hvisor:
            self.record_activity(
                user=identity.current.user,
                service="XMLRPC",
                action="Changed",
                field="Hypervisor",
                old=self.hypervisor,
                new=hvisor,
            )
            self.hypervisor = hvisor

    def updateArch(self, archinfo):
        for arch in archinfo:
            new_arch = Arch.by_name(arch)
            if new_arch not in self.arch:
                self.arch.append(new_arch)
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Added",
                    field="Arch",
                    old=None,
                    new=new_arch.arch,
                )

    def updateDisk(self, diskinfo):
        for olddisk in list(self.disks):
            exists = False
            for newdisk in diskinfo["Disks"]:
                if olddisk.matches(newdisk):
                    exists = True
                    break
            if not exists:
                self.disks.remove(olddisk)
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Removed",
                    field="Disk:size",
                    old=str(olddisk.size),
                )
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Removed",
                    field="Disk:sector_size",
                    old=str(olddisk.sector_size),
                )
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Removed",
                    field="Disk:phys_sector_size",
                    old=str(olddisk.phys_sector_size),
                )
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Removed",
                    field="Disk:model",
                    old=olddisk.model,
                )

        for newdisk in diskinfo["Disks"]:
            exists = False
            for olddisk in self.disks:
                if olddisk.matches(newdisk):
                    exists = True
                    break
            if not exists:
                self.disks.append(Disk(**newdisk))
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Added",
                    field="Disk:size",
                    new=str(newdisk["size"]),
                )
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Added",
                    field="Disk:sector_size",
                    new=str(newdisk["sector_size"]),
                )
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Added",
                    field="Disk:phys_sector_size",
                    new=str(newdisk["phys_sector_size"]),
                )
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Added",
                    field="Disk:model",
                    new=str(newdisk["model"]),
                )

    def updateDevices(self, deviceinfo):
        currentDevices = []
        for device in deviceinfo:
            device_class = DeviceClass.lazy_create(device_class=device["type"])
            mydevice = Device.lazy_create(
                vendor_id=device["vendorID"],
                device_id=device["deviceID"],
                subsys_vendor_id=device["subsysVendorID"],
                subsys_device_id=device["subsysDeviceID"],
                bus=device["bus"],
                driver=device["driver"],
                device_class_id=device_class.id,
                description=device["description"],
                fw_version=device.get("fw_version", None),
            )
            if mydevice not in self.devices:
                self.devices.append(mydevice)
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Added",
                    field="Device",
                    old=None,
                    new=mydevice.id,
                )
            currentDevices.append(mydevice)
        # Remove any old entries
        for device in self.devices[:]:
            if device not in currentDevices:
                self.devices.remove(device)
                self.record_activity(
                    user=identity.current.user,
                    service="XMLRPC",
                    action="Removed",
                    field="Device",
                    old=device.id,
                    new=None,
                )

    def updateCpu(self, cpuinfo):
        # Remove all old CPU data
        if self.cpu:
            for flag in self.cpu.flags:
                session.delete(flag)
            session.delete(self.cpu)

        # Create new Cpu
        cpu = Cpu(
            vendor=cpuinfo["vendor"],
            model=cpuinfo["model"],
            model_name=cpuinfo["modelName"],
            family=cpuinfo["family"],
            stepping=cpuinfo["stepping"],
            speed=cpuinfo["speed"],
            processors=cpuinfo["processors"],
            cores=cpuinfo["cores"],
            sockets=cpuinfo["sockets"],
            flags=cpuinfo["CpuFlags"],
        )

        self.cpu = cpu
        self.record_activity(
            user=identity.current.user,
            service="XMLRPC",
            action="Changed",
            field="CPU",
            old=None,
            new=None,
        )  # XXX find a good way to record the actual changes

    def updateNuma(self, numainfo):
        if self.numa:
            session.delete(self.numa)
        if numainfo.get("nodes", None) is not None:
            self.numa = Numa(nodes=numainfo["nodes"])
        self.record_activity(
            user=identity.current.user,
            service="XMLRPC",
            action="Changed",
            field="NUMA",
            old=None,
            new=None,
        )  # XXX find a good way to record the actual changes

    def excluded_osmajor_byarch(self, arch):
        """
        List excluded osmajor for system by arch
        """
        excluded = (
            ExcludeOSMajor.query.join(ExcludeOSMajor.system)
            .join(ExcludeOSMajor.arch)
            .filter(and_(System.id == self.id, Arch.id == arch.id))
        )
        return excluded

    def excluded_osversion_byarch(self, arch):
        """
        List excluded osversion for system by arch
        """
        excluded = (
            ExcludeOSVersion.query.join(ExcludeOSVersion.system)
            .join(ExcludeOSVersion.arch)
            .filter(and_(System.id == self.id, Arch.id == arch.id))
        )
        return excluded

    def distros(self, query=None):
        """
        List of distros that support this system
        """
        if not query:
            query = Distro.query
        # Tempting to use exists() here but it will not work due to the inner
        # query also joining to distro, so we cannot correlate... instead we
        # must join against the distro_tree subquery
        trees_subquery = (
            self.distro_trees()
            .with_entities(Distro.id.distinct().label("inner_distro_id"))
            .subquery("inner_distro_trees")
        )
        query = query.join(trees_subquery, trees_subquery.c.inner_distro_id == Distro.id)
        return query

    def distro_trees(self, only_in_lab=True, query=None, osmajor_name=None):
        """
        List of distro trees that support this system
        """
        if not query:
            query = DistroTree.query
        query = (
            query.join(DistroTree.distro)
            .join(Distro.osversion)
            .join(OSVersion.osmajor)
            .options(
                contains_eager(DistroTree.distro)
                .contains_eager(Distro.osversion)
                .contains_eager(OSVersion.osmajor)
            )
        )
        if osmajor_name:
            query = query.filter(OSMajor.osmajor == osmajor_name)
        if only_in_lab:
            query = query.filter(
                DistroTree.lab_controller_assocs.any(
                    LabControllerDistroTree.lab_controller == self.lab_controller
                )
            )
        else:
            query = query.filter(DistroTree.lab_controller_assocs.any())
        query = (
            query.filter(DistroTree.arch_id.in_([a.id for a in self.arch]))
            .filter(
                not_(
                    OSMajor.excluded_osmajors.any(
                        and_(
                            ExcludeOSMajor.system == self,
                            ExcludeOSMajor.arch_id == DistroTree.arch_id,
                        )
                    ).correlate(DistroTree.__table__)
                )
            )
            .filter(
                not_(
                    OSVersion.excluded_osversions.any(
                        and_(
                            ExcludeOSVersion.system == self,
                            ExcludeOSVersion.arch_id == DistroTree.arch_id,
                        )
                    ).correlate(DistroTree.__table__)
                )
            )
        )
        return query

    def distro_tree_for_inventory(self):
        # if none of the "preferred" distro trees were found
        # pick the most recent RELEASED tree
        # If no RELEASED tree, pick the most recent one
        supported_distro_trees = self.distro_trees()
        for osmajor in config.get("beaker.inventory_osmajors"):
            preferred_distro_trees = self.distro_trees(osmajor_name=ensure_text(osmajor))
            if preferred_distro_trees.count():
                supported_distro_trees = preferred_distro_trees
                break

        # Prefer x86_64 over i386, ppc64 over ppc64le, s390x over s390
        if supported_distro_trees.count():
            supported_distro_tree_archs = [dt.arch.arch for dt in supported_distro_trees.all()]
            if "x86_64" in supported_distro_tree_archs and len(supported_distro_tree_archs) != 1:
                supported_distro_trees = supported_distro_trees.filter(
                    DistroTree.arch == Arch.by_name("x86_64")
                )
            if "ppc64" in supported_distro_tree_archs and len(supported_distro_tree_archs) != 1:
                supported_distro_trees = supported_distro_trees.filter(
                    DistroTree.arch == Arch.by_name("ppc64")
                )
            if "s390x" in supported_distro_tree_archs and len(supported_distro_tree_archs) != 1:
                supported_distro_trees = supported_distro_trees.filter(
                    DistroTree.arch == Arch.by_name("s390x")
                )

            released = supported_distro_trees.filter(Distro.tags.contains("RELEASED"))
            if released.count():
                distro_tree = released.order_by(Distro.date_created.desc()).first()
            else:
                distro_tree = supported_distro_trees.order_by(Distro.date_created.desc()).first()
            return distro_tree
        return None

    def action_release(self, service="Scheduler"):
        # Attempt to remove Netboot entry and turn off machine
        self.clear_netboot(service=service)
        if self.release_action == ReleaseAction.power_off:
            self.action_power(action="off", service=service)
        elif self.release_action == ReleaseAction.leave_on:
            self.action_power(action="on", service=service)
        elif self.release_action == ReleaseAction.reprovision:
            if self.reprovision_distro_tree:
                # There are plenty of things that can go wrong here if the
                # system or distro tree is misconfigured. But we don't want
                # that to prevent the recipe from being stopped, so we log
                # and ignore any errors.
                try:
                    from bkr.server.kickstart import generate_kickstart

                    install_options = self.manual_provision_install_options(
                        self.reprovision_distro_tree
                    )
                    installation = self.reprovision_distro_tree.create_installation_from_tree()
                    installation.tree_url = self.reprovision_distro_tree.url_in_lab(
                        lab_controller=self.lab_controller
                    )

                    ks_keyword = install_options.ks_meta.get("ks_keyword", "inst.ks")
                    if ks_keyword not in install_options.kernel_options:
                        rendered_kickstart = generate_kickstart(
                            install_options=install_options,
                            installation=installation,
                            distro_tree=self.reprovision_distro_tree,
                            system=self,
                            user=self.owner,
                        )
                        install_options.kernel_options[ks_keyword] = rendered_kickstart.link
                    else:
                        rendered_kickstart = None
                    by_kernel = (
                        ImageType.uimage
                        if self.kernel_type and self.kernel_type.uboot
                        else ImageType.kernel
                    )
                    by_initrd = (
                        ImageType.uinitrd
                        if self.kernel_type and self.kernel_type.uboot
                        else ImageType.initrd
                    )
                    kernel_type = (
                        self.kernel_type if self.kernel_type else KernelType.by_name("default")
                    )
                    installation.kernel_path = self.reprovision_distro_tree.image_by_type(
                        by_kernel, kernel_type
                    ).path
                    installation.initrd_path = self.reprovision_distro_tree.image_by_type(
                        by_initrd, kernel_type
                    ).path
                    installation.kernel_options = install_options.kernel_options_str
                    installation.rendered_kickstart = rendered_kickstart
                    self.installations.append(installation)
                    self.configure_netboot(installation=installation, service=service)
                    self.action_power(action="reboot", installation=installation, service=service)
                except Exception:
                    log.exception(
                        "Failed to re-provision %s on %s, ignoring",
                        self.reprovision_distro_tree,
                        self,
                    )
        else:
            raise ValueError("Not a valid ReleaseAction: %r" % self.release_action)

    def configure_netboot(self, installation, service="Scheduler"):
        if not self.lab_controller:
            return None
        self.enqueue_command("clear_logs", service=service, installation=installation)
        return self.enqueue_command("configure_netboot", service=service, installation=installation)

    def action_power(self, action="reboot", installation=None, service="Scheduler", delay=0):
        if not self.lab_controller or not self.power:
            return None
        if action == "reboot":
            self.enqueue_command(
                "off",
                service=service,
                installation=installation,
                delay=delay,
                quiescent_period=self.power.power_quiescent_period,
            )
            return self.enqueue_command(
                "on",
                service=service,
                installation=installation,
                delay=delay,
                quiescent_period=self.power.power_quiescent_period,
            )
        return self.enqueue_command(
            action,
            service=service,
            installation=installation,
            delay=delay,
            quiescent_period=self.power.power_quiescent_period,
        )

    def clear_netboot(self, installation=None, service="Scheduler"):
        if not self.lab_controller:
            return None
        return self.enqueue_command("clear_netboot", service=service, installation=installation)

    def enqueue_command(
        self, action, service, installation=None, quiescent_period=None, delay=None
    ):
        try:
            user = identity.current.user
        except Exception:
            user = None
        activity = Command(
            system=self, user=user, service=service, action=action, status=CommandStatus.queued
        )
        if installation:
            activity.installation = installation
        if quiescent_period:
            activity.quiescent_period = quiescent_period
        if delay:
            activity.delay_until = utcnow() + timedelta(seconds=delay)
        session.add(activity)
        session.flush()
        # Force the 'command_queue' attribute to be re-loaded from the db if
        # anything else accesses it later, since SQLAlchemy will have put the
        # newly inserted command at the end instead of at the front where we
        # expect it to be, according to the custom order_by on 'command_queue'.
        session.expire(self, ["command_queue"])
        return activity

    def __repr__(self):
        return self.fqdn

    @property
    def href(self):
        """Returns a relative URL for this system's page."""
        return urllib.parse.quote(("/view/%s" % self.fqdn).encode("utf8"))

    def report_problem_href(self, **kwargs):
        return url("/report_problem", system_id=self.id, **kwargs)

    def mark_broken(self, reason, recipe=None, service="Scheduler"):
        """Sets the system status to Broken and notifies its owner."""
        try:
            user = identity.current.user
        except Exception:
            user = None
        log.warning("Marking system %s as broken" % self.fqdn)
        self.record_activity(
            user=user,
            service=service,
            action="Changed",
            field="Status",
            old=str(self.status),
            new="Broken",
        )
        self.status = SystemStatus.broken
        self.date_modified = utcnow()
        mail.broken_system_notify(self, reason, recipe)

    def suspicious_abort(self):
        # Delayed import to avoid circular dependency
        from . import Recipe

        if self.status == SystemStatus.broken:
            return  # nothing to do
        if self.type != SystemType.machine:
            return  # prototypes get more leeway, and virtual machines can't really "break"...
        reliable_distro_tag = get("beaker.reliable_distro_tag", None)
        if not reliable_distro_tag:
            return
        # Since its last status change, has this system had an
        # uninterrupted run of aborted recipes leading up to this one, with
        # at least two different STABLE distros?
        # XXX this query is stupidly big, I need to do something about it
        session.flush()
        status_change_subquery = (
            session.query(func.max(SystemActivity.created))
            .filter(
                and_(
                    SystemActivity.system_id == self.id,
                    SystemActivity.field_name == "Status",
                    SystemActivity.action == "Changed",
                )
            )
            .scalar_subquery()
        )
        nonsuspicious_aborted_recipe_subquery = (
            self.dyn_recipes.filter(not_(Recipe.is_suspiciously_aborted))
            .with_entities(func.max(Recipe.finish_time))
            .scalar_subquery()
        )
        count = (
            self.dyn_recipes.join(Recipe.distro_tree)
            .join(DistroTree.distro)
            .filter(
                and_(
                    Distro.tags.contains(ensure_text(reliable_distro_tag)),
                    Recipe.start_time > func.ifnull(status_change_subquery, self.date_added),
                    Recipe.finish_time > nonsuspicious_aborted_recipe_subquery.correlate(None),
                )
            )
            .with_entities(func.count(DistroTree.id.distinct()))
            .scalar()
        )
        if count >= 2:
            # Broken!
            metrics.increment("counters.suspicious_aborts")
            reason = "System has a run of aborted recipes with reliable distros"
            log.warning(reason)
            self.mark_broken(reason=reason)

    def reserve_manually(self, service, user=None):
        if user is None:
            user = identity.current.user
        self._check_can_reserve(user)
        if not self.can_reserve_manually(user):
            raise BX(
                "Cannot manually reserve automated system, "
                "without borrowing it first. Schedule a job instead"
            )
        return self._reserve(service, user, "manual")

    def reserve_for_recipe(self, service, user=None):
        if user is None:
            user = identity.current.user
        self._check_can_reserve(user)
        return self._reserve(service, user, "recipe")

    def _check_can_reserve(self, user):
        # Throw an exception if the given user can't reserve the system.
        if self.user is not None and self.user == user:
            raise StaleSystemUserException("User %s has already reserved system %s" % (user, self))
        if not self.can_reserve(user):
            raise InsufficientSystemPermissions("User %s cannot reserve system %s" % (user, self))
        if self.loaned:
            # loans give exclusive rights to reserve
            if user != self.loaned and user != self.owner:
                raise InsufficientSystemPermissions(
                    "User %s cannot reserve "
                    "system %s while it is loaned to user %s" % (user, self, self.loaned)
                )

    def _reserve(self, service, user, reservation_type):
        # Atomic operation to reserve the system
        session.flush()
        updated = session.connection().execute(
            update(System)
            .where(System.id == self.id, System.user_id == None)
            .values(user_id=user.user_id)
        )
        if updated.rowcount != 1:
            raise StaleSystemUserException("System %r is already reserved" % self)
        self.user = user  # do it here too, so that the ORM is aware
        self.scheduler_status = SystemSchedulerStatus.reserved
        reservation = Reservation(user=user, type=reservation_type)
        self.reservations.append(reservation)
        self.record_activity(
            user=user, service=service, action="Reserved", field="User", old="", new=user.user_name
        )
        log.debug(
            "Created reservation for system %r with type %r, service %r, user %r",
            self,
            reservation_type,
            service,
            user,
        )
        return reservation

    def unreserve(self, reservation, service=None, user=None):
        if user is None:
            user = identity.current.user

        if self.user is None:
            raise BX("System is not reserved")
        if not self.can_unreserve(user):
            raise InsufficientSystemPermissions(
                "User %s cannot unreserve system %s, reserved by %s" % (user, self, self.user)
            )

        # Update reservation atomically first, to avoid races
        session.flush()
        updated = session.connection().execute(
            update(Reservation)
            .where(Reservation.id == reservation.id, Reservation.finish_time == None)
            .values(finish_time=utcnow())
        )
        if updated.rowcount != 1:
            raise BX("System does not have an open reservation")
        session.expire(reservation, ["finish_time"])
        old_user = self.user
        self.user = None
        self.scheduler_status = SystemSchedulerStatus.pending
        self.action_release(service=service)
        self.record_activity(
            user=user,
            service=service,
            action="Returned",
            field="User",
            old=old_user.user_name,
            new="",
        )

    def add_note(self, text, user, service="WEBUI"):
        note = Note(user=user, text=text)
        self.notes.append(note)
        self.record_activity(
            user=user, service=service, action="Added", field="Note", old="", new=text
        )
        self.date_modified = utcnow()
        return note

    def abort_queued_commands(self, msg):
        """
        Selects all items in the command_queue in queued status and changes them to aborted
        :param msg: Explanation for why commands are aborted
        """
        queued_commands = self.dyn_command_queue.filter_by(status=CommandStatus.queued)
        for c in queued_commands:
            c.abort(msg)

    cc = association_proxy("_system_ccs", "email_address")


@event.listens_for(System.lab_controller, "set")
def lab_controller_changed(system, new_controller, old_controller, dontcare):
    if old_controller is None or old_controller is NEVER_SET:
        return
    if new_controller is None:
        system.abort_queued_commands("System disassociated from lab controller")


@event.listens_for(System.status, "set")
def set_removed_status(system, new_status, oldstatus, dontcare):
    """
    Aborts any queued commands if the system is marked as Removed
    """
    if oldstatus is None or oldstatus is NEVER_SET:
        return
    if new_status == SystemStatus.removed:
        system.abort_queued_commands("System marked as removed")


@event.listens_for(System.status, "set", active_history=True, retval=True)
def add_system_status_duration(system, child, oldchild, initiator):
    log.debug("%r status changed from %r to %r", system, oldchild, child)
    if child == oldchild:
        return child
    if oldchild in (None, NEVER_SET):
        # First time system.status has been set, there will be no duration
        # rows yet.
        assert not system.status_durations
        system.status_durations.insert(0, SystemStatusDuration(status=child))
        return child
    # Otherwise, there should be exactly one "open" duration row,
    # with NULL finish_time.
    open_sd = system.status_durations[0]
    assert open_sd.finish_time is None
    assert open_sd.status == oldchild
    if open_sd in session.new:
        # The current open row is not actually persisted yet. This
        # happens when system.status is set more than once in
        # a session. In this case we can just update the same row and
        # return, no reason to insert another.
        open_sd.status = child
        return child
    # Need to close the open row using a conditional UPDATE to ensure
    # we don't race with another transaction
    now = utcnow()
    if (
        session.query(SystemStatusDuration)
        .filter_by(finish_time=None, id=open_sd.id)
        .update({"finish_time": now}, synchronize_session=False)
        != 1
    ):
        raise RuntimeError("System status updated in another transaction")
    # Make the ORM aware of it as well
    open_sd.finish_time = now
    system.status_durations.insert(0, SystemStatusDuration(status=child))
    return child


@event.listens_for(System.custom_access_policy, "set")
def update_active_access_policy(system, policy, old_policy, initiator):
    system.active_access_policy = policy


# When certain attributes change, it may affect whether the system is able to
# run a recipe. So we flip its .scheduler_status to pending, to make the
# scheduler re-evaluate it.


@event.listens_for(System.lab_controller, "set")
def mark_system_pending_when_lab_controller_changes(system, new_value, old_value, initiator):
    if new_value is not None and system.scheduler_status == SystemSchedulerStatus.idle:
        log.debug("Idle system %s changed lab controller, flagging it for scheduling", system)
        system.scheduler_status = SystemSchedulerStatus.pending


@event.listens_for(System.status, "set")
def mark_system_pending_when_automated(system, new_value, old_value, initiator):
    if (
        new_value == SystemStatus.automated
        and system.scheduler_status == SystemSchedulerStatus.idle
    ):
        log.debug("Idle system %s changed to Automated, flagging it for scheduling", system)
        system.scheduler_status = SystemSchedulerStatus.pending


@event.listens_for(System.loaned, "set")
def mark_system_pending_when_lent(system, new_value, old_value, initiator):
    if new_value != old_value and system.scheduler_status == SystemSchedulerStatus.idle:
        log.debug("Idle system %s changed loan status, flagging it for scheduling", system)
        system.scheduler_status = SystemSchedulerStatus.pending


@event.listens_for(System.user, "set")
def mark_system_pending_when_manual_reservation_is_returned(
    system, new_value, old_value, initiator
):
    if new_value is None and system.scheduler_status == SystemSchedulerStatus.idle:
        log.debug("Idle system %s reservation was returned, flagging it for scheduling", system)
        system.scheduler_status = SystemSchedulerStatus.pending


@event.listens_for(DistroTree.lab_controller_assocs, "append")
def mark_systems_pending_when_distro_tree_added_to_lab(
    distro_tree, lab_controller_assoc, initiator
):
    # If this distro tree is appearing in a new lab for the first time, there
    # may be some idle systems which can now be paired up with queued recipes,
    # where previously they were being excluded because the tree was not
    # available in the lab.
    # Rather than finding those directly, let's just look for systems which
    # *could* potentially be affected, and set them to "pending" so that the
    # scheduler re-evalutes them on its next iteration.
    lab_controller = lab_controller_assoc.lab_controller
    assert lab_controller is not None
    log.debug("Flagging idle systems in %s for scheduling due to distro import", lab_controller)
    # delayed import to avoid circular dependency
    from bkr.server.model.scheduler import Recipe, machine_guest_map, system_recipe_map

    guestrecipe = aliased(Recipe, name="guestrecipe")
    System.query.filter(System.lab_controller == lab_controller).filter(
        System.scheduler_status == SystemSchedulerStatus.idle
    ).filter(
        or_(
            System.queued_recipes.any(Recipe.distro_tree == distro_tree),
            select(Recipe.id)
            .join(system_recipe_map, system_recipe_map.c.recipe_id == Recipe.id)
            .join(machine_guest_map, machine_guest_map.c.machine_recipe_id == Recipe.id)
            .join(guestrecipe, guestrecipe.id == machine_guest_map.c.guest_recipe_id)
            .where(guestrecipe.distro_tree_id == distro_tree.id)
            .where(system_recipe_map.c.system_id == System.id)
            .exists(),
        )
    ).update(dict(scheduler_status=SystemSchedulerStatus.pending), synchronize_session=False)


system_pool_map = Table(
    "system_pool_map",
    DeclarativeMappedObject.metadata,
    Column(
        "system_id",
        Integer,
        ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "pool_id",
        Integer,
        ForeignKey("system_pool.id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
    ),
    mysql_engine="InnoDB",
)


class SystemPoolActivity(Activity):
    __tablename__ = "system_pool_activity"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, ForeignKey("activity.id"), primary_key=True)
    pool_id: Mapped[int] = mapped_column(Integer, ForeignKey("system_pool.id"), nullable=False)
    object_id = synonym("pool_id")
    object = relationship("SystemPool", back_populates="activity")
    __mapper_args__ = {"polymorphic_identity": "system_pool_activity"}

    def object_name(self):
        return "System Pool: %s" % self.object.name

    def __json__(self):
        result = super().__json__()
        result["pool"] = self.object
        return result


class SystemPool(DeclarativeMappedObject, ActivityMixin):
    __tablename__ = "system_pool"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    name: Mapped[str] = mapped_column(Unicode(255), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Unicode(4000))
    owning_group_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tg_group.group_id"))
    owning_group = relationship("Group", uselist=False, back_populates="system_pools")
    owning_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tg_user.user_id"))
    owning_user = relationship(User, uselist=False, back_populates="system_pools")
    systems = relationship("System", secondary="system_pool_map", back_populates="pools")
    activity = relationship(
        SystemPoolActivity,
        back_populates="object",
        cascade="all, delete",
        order_by=[SystemPoolActivity.__table__.c.id.desc()],
    )
    activity_type = SystemPoolActivity
    access_policy_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("system_access_policy.id", name="system_pool_access_policy_id_fk"),
        nullable=False,
    )
    access_policy = relationship(
        "SystemAccessPolicy", cascade="all, delete", back_populates="system_pool", uselist=False
    )

    def __str__(self):
        return self.name

    def __repr__(self):
        return "SystemPool(name=%r, owning_user=%r, owning_group=%r)" % (
            self.name,
            self.owning_user,
            self.owning_group,
        )

    def __json__(self):
        data = {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "owner": self.owner,
            "access_policy": self.access_policy,
        }
        if identity.current.user:
            user = identity.current.user
            data["can_edit"] = self.can_edit(user)
            data["can_edit_policy"] = self.can_edit_policy(user)
            data["systems"] = [
                system.fqdn if system.visible_to_user(user) else "<restricted>"
                for system in self.systems
            ]
        else:
            data["can_edit"] = False
            data["can_edit_policy"] = False
            data["systems"] = [
                system.fqdn if system.visible_to_anonymous else "<restricted>"
                for system in self.systems
            ]
        return data

    @validates("owning_group", "owning_user")
    def validate_owner(self, key, owner):
        # System pool cannot have both an owning group and an owning user
        if (key == "owning_group" and owner and self.owning_user) or (
            key == "owning_user" and owner and self.owning_group
        ):
            raise ValueError("System pool can have either an user or a group as owner")
        return owner

    @validates("name")
    def validate_name(self, key, name):
        if not name:
            raise ValueError("Pool name cannot be empty")
        if "/" in name:
            raise ValueError('Pool name cannot contain "/"')
        if name != name.strip():
            raise ValueError("Pool name must not cannot contain leading or trailing whitespace")
        return name

    @classmethod
    def by_name(cls, pool_name, lockmode=False):
        if lockmode:
            return query_with_lockmode(cls.query, lockmode).filter(cls.name == pool_name).one()
        return cls.query.filter(cls.name == pool_name).one()

    def has_owner(self, user):
        if (self.owning_group and self.owning_group in user.groups) or (
            self.owning_user and self.owning_user.user_id == user.user_id
        ):
            return True
        return False

    def can_edit(self, user):
        return self.has_owner(user=user) or user.is_admin()

    def can_edit_policy(self, user):
        return self.can_edit(user) or self.access_policy.grants(user, SystemPermission.edit_policy)

    @property
    def href(self):
        """Returns a relative URL for this system pool's page."""
        return urllib.parse.quote(("/pools/%s/" % self.name).encode("utf8"))

    @property
    def owner(self):
        return self.owning_user or self.owning_group

    def change_owner(self, user=None, group=None, service="HTTP"):
        old_owner = self.owner
        if user is not None:
            if user != self.owner:
                if self.owning_group:
                    self.owning_group = None
                self.owning_user = user
        if group is not None:
            if group != self.owner:
                if self.owning_user:
                    self.owning_user = None
                self.owning_group = group
        if old_owner != self.owner:
            self.record_activity(
                user=identity.current.user,
                service=service,
                action="Changed",
                field="Owner",
                old="%s" % old_owner,
                new="%s" % self.owner,
            )


class SystemCc(DeclarativeMappedObject):
    __tablename__ = "system_cc"
    __table_args__ = {"mysql_engine": "InnoDB"}
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", ondelete="CASCADE", onupdate="CASCADE"), primary_key=True
    )
    system = relationship(System, back_populates="_system_ccs")
    email_address: Mapped[str] = mapped_column(Unicode(255), primary_key=True, index=True)

    def __init__(self, email_address):
        super().__init__()
        self.email_address = email_address


class Hypervisor(DeclarativeMappedObject):
    __tablename__ = "hypervisor"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    hypervisor: Mapped[str] = mapped_column(Unicode(100), nullable=False)

    def __repr__(self):
        return "%s(%r)" % (self.__class__.__name__, self.hypervisor)

    def __str__(self):
        return self.hypervisor

    def __json__(self):
        return str(self)

    @classmethod
    def get_all_types(cls):
        """
        return an array of tuples containing id, hypervisor
        """
        return [(hvisor.id, hvisor.hypervisor) for hvisor in cls.query]

    @classmethod
    def get_all_names(cls):
        return [h.hypervisor for h in cls.query]

    @classmethod
    def by_name(cls, hvisor):
        try:
            return cls.query.filter_by(hypervisor=hvisor).one()
        except NoResultFound:
            raise ValueError("No such hypervisor %r" % hvisor)


class SystemAccessPolicy(DeclarativeMappedObject):
    """
    A list of rules controlling who is allowed to do what to a system.
    """

    __tablename__ = "system_access_policy"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, nullable=False, primary_key=True)
    # Depending on whether a policy belongs to a System or a SystemPool,
    # system or system_pool will be either set or None. They are mutually
    # exclusive.
    system = relationship(
        System,
        back_populates="custom_access_policy",
        uselist=False,
        foreign_keys="System.custom_access_policy_id",
    )
    system_pool = relationship(
        "SystemPool",
        uselist=False,
        back_populates="access_policy",
    )
    rules = relationship(
        "SystemAccessPolicyRule", back_populates="policy", cascade="all, delete, delete-orphan"
    )

    def __json__(self):
        return {
            "id": self.id,
            "rules": self.rules,
            "possible_permissions": [
                {"value": str(permission), "label": str(permission.label)}
                for permission in SystemPermission
            ],
        }

    def __str__(self):
        if self.system:
            return "Custom access policy"
        if self.system_pool:
            return "Pool policy: %s" % self.system_pool.name

    @classmethod
    def empty_json(cls):
        """
        Returns the JSON representation of a default empty policy, to be used
        in the cases where a system's policy has not been initialized yet.
        """
        return {
            "id": None,
            "rules": [],
            "possible_permissions": [
                {"value": str(permission), "label": str(permission.label)}
                for permission in SystemPermission
            ],
        }

    @hybrid_method
    def grants(self, user, permission):
        """
        Does this policy grant the given permission to the given user?
        """
        return any(
            rule.permission == permission
            and (rule.user == user or rule.group in user.groups or rule.everybody)
            for rule in self.rules
        )

    @grants.expression
    def grants(cls, user, permission):
        # need to avoid passing an empty list to in_
        clauses = [SystemAccessPolicyRule.user == user, SystemAccessPolicyRule.everybody]
        if user.groups:
            clauses.append(SystemAccessPolicyRule.group_id.in_([g.group_id for g in user.groups]))
        return cls.rules.any(and_(SystemAccessPolicyRule.permission == permission, or_(*clauses)))

    @hybrid_method
    def grants_everybody(self, permission):
        """
        Does this policy grant the given permission to all users?
        """
        return any(rule.permission == permission and rule.everybody for rule in self.rules)

    @grants_everybody.expression
    def grants_everybody(cls, permission):
        return cls.rules.any(
            and_(SystemAccessPolicyRule.permission == permission, SystemAccessPolicyRule.everybody)
        )

    def add_rule(self, permission, user=None, group=None, everybody=False):
        """
        Pass either user, or group, or everybody=True.
        """
        if user is not None and group is not None:
            raise RuntimeError("Rules are for a user or a group, not both")
        if user is None and group is None and not everybody:
            raise RuntimeError("Did you mean to pass everybody=True to add_rule?")
        session.flush()  # make sure self is persisted, for lazy_create
        self.rules.append(
            SystemAccessPolicyRule.lazy_create(
                policy_id=self.id,
                permission=permission,
                user_id=user.user_id if user else None,
                group_id=group.group_id if group else None,
            )
        )
        return self.rules[-1]


class SystemAccessPolicyRule(DeclarativeMappedObject):
    """
    A single rule in a system access policy. Policies can have one or more of these.

    The existence of a row in this table means that the given permission is
    granted to the given user or group in this policy.
    """

    __tablename__ = "system_access_policy_rule"
    __table_args__ = {"mysql_engine": "InnoDB"}

    # It would be nice to have a constraint like:
    #    UniqueConstraint('policy_id', 'user_id', 'group_id', 'permission')
    # but we can't because user_id and group_id are NULLable and MySQL has
    # non-standard behaviour for that which makes the constraint useless :-(

    id: Mapped[int] = mapped_column(Integer, nullable=False, primary_key=True)
    policy_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("system_access_policy.id", name="system_access_policy_rule_policy_id_fk"),
        nullable=False,
    )
    policy = relationship(SystemAccessPolicy, back_populates="rules")
    # Either user or group is set, to indicate who the rule applies to.
    # If both are NULL, the rule applies to everyone.
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tg_user.user_id", name="system_access_policy_rule_user_id_fk")
    )
    user = relationship(User, back_populates="system_access_policy_rules")
    group_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tg_group.group_id", name="system_access_policy_rule_group_id_fk")
    )
    group = relationship(Group, back_populates="system_access_policy_rules")
    permission: Mapped[SystemPermission] = mapped_column(SystemPermission.db_type(), nullable=False)

    def __repr__(self):
        return "<grant %s to %s>" % (self.permission, self.group or self.user or "everybody")

    def __json__(self):
        return {
            "id": self.id,
            "user": self.user.user_name if self.user else None,
            "group": self.group.group_name if self.group else None,
            "everybody": self.everybody,
            "permission": str(self.permission),
        }

    @hybrid_property
    def everybody(self):
        return (self.user == None) & (self.group == None)

    @property
    def activity_value(self):
        """
        How we represent this rule in activity records.
        """
        if self.group:
            return "Group:%s:%s" % (self.group.group_name, self.permission)
        if self.user:
            return "User:%s:%s" % (self.user.user_name, self.permission)
        if self.everybody:
            return "Everybody::%s" % self.permission

    def record_creation(self, service="WEBUI"):
        if self.policy.system_pool:
            object = self.policy.system_pool
        else:
            object = self.policy.system
        object.record_activity(
            user=identity.current.user,
            service=service,
            action="Added",
            field="Access Policy Rule",
            new=self.activity_value,
        )

    def record_deletion(self, service="WEBUI"):
        if self.policy.system_pool:
            object = self.policy.system_pool
        else:
            object = self.policy.system
        object.record_activity(
            user=identity.current.user,
            service=service,
            action="Removed",
            field="Access Policy Rule",
            old=self.activity_value,
        )


class Provision(DeclarativeMappedObject):
    __tablename__ = "provision"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    system = relationship(System, back_populates="provisions")
    ks_meta: Mapped[str | None] = mapped_column(String(1024))
    kernel_options: Mapped[str | None] = mapped_column(String(1024))
    kernel_options_post: Mapped[str | None] = mapped_column(String(1024))
    arch_id: Mapped[int] = mapped_column(Integer, ForeignKey("arch.id"), nullable=False)
    arch = relationship(Arch)
    provision_families = relationship(
        "ProvisionFamily",
        collection_class=attribute_mapped_collection("osmajor"),
        cascade="all, delete, delete-orphan",
    )


class ProvisionFamily(DeclarativeMappedObject):
    __tablename__ = "provision_family"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    provision_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("provision.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    osmajor_id: Mapped[int] = mapped_column(Integer, ForeignKey("osmajor.id"), nullable=False)
    osmajor = relationship(OSMajor)
    ks_meta: Mapped[str | None] = mapped_column(String(1024))
    kernel_options: Mapped[str | None] = mapped_column(String(1024))
    kernel_options_post: Mapped[str | None] = mapped_column(String(1024))
    provision_family_updates = relationship(
        "ProvisionFamilyUpdate",
        collection_class=attribute_mapped_collection("osversion"),
        cascade="all, delete, delete-orphan",
    )


class ProvisionFamilyUpdate(DeclarativeMappedObject):
    __tablename__ = "provision_update_family"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    provision_family_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("provision_family.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    osversion_id: Mapped[int] = mapped_column(Integer, ForeignKey("osversion.id"), nullable=False)
    osversion = relationship(OSVersion)
    ks_meta: Mapped[str | None] = mapped_column(String(1024))
    kernel_options: Mapped[str | None] = mapped_column(String(1024))
    kernel_options_post: Mapped[str | None] = mapped_column(String(1024))


class ExcludeOSMajor(DeclarativeMappedObject):
    __tablename__ = "exclude_osmajor"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    system = relationship(System, back_populates="excluded_osmajor")
    arch_id: Mapped[int] = mapped_column(Integer, ForeignKey("arch.id"), nullable=False)
    arch = relationship(Arch)
    osmajor_id: Mapped[int] = mapped_column(Integer, ForeignKey("osmajor.id"), nullable=False)
    osmajor = relationship(OSMajor, back_populates="excluded_osmajors")


class ExcludeOSVersion(DeclarativeMappedObject):
    __tablename__ = "exclude_osversion"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    system = relationship(System, back_populates="excluded_osversion")
    arch_id: Mapped[int] = mapped_column(Integer, ForeignKey("arch.id"), nullable=False)
    arch = relationship(Arch)
    osversion_id: Mapped[int] = mapped_column(Integer, ForeignKey("osversion.id"), nullable=False)
    osversion = relationship(OSVersion, back_populates="excluded_osversions")


class LabInfo(DeclarativeMappedObject):
    __tablename__ = "labinfo"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    system = relationship(System, back_populates="labinfo")
    orig_cost: Mapped[Decimal | None] = mapped_column(
        Numeric(precision=16, scale=2, asdecimal=True)
    )
    curr_cost: Mapped[Decimal | None] = mapped_column(
        Numeric(precision=16, scale=2, asdecimal=True)
    )
    dimensions: Mapped[str | None] = mapped_column(String(255))
    weight: Mapped[float | None] = mapped_column(Numeric(10, 0, asdecimal=False))
    wattage: Mapped[float | None] = mapped_column(Numeric(10, 0, asdecimal=False))
    cooling: Mapped[float | None] = mapped_column(Numeric(10, 0, asdecimal=False))

    fields = ["orig_cost", "curr_cost", "dimensions", "weight", "wattage", "cooling"]


class Cpu(DeclarativeMappedObject):
    __tablename__ = "cpu"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    system = relationship(System, back_populates="cpu")
    vendor: Mapped[str | None] = mapped_column(String(255))
    model: Mapped[int | None] = mapped_column(Integer)
    model_name: Mapped[str | None] = mapped_column(String(255))
    family: Mapped[int | None] = mapped_column(Integer)
    stepping: Mapped[int | None] = mapped_column(Integer)
    speed: Mapped[float | None] = mapped_column(Float)
    processors: Mapped[int | None] = mapped_column(Integer)
    cores: Mapped[int | None] = mapped_column(Integer)
    sockets: Mapped[int | None] = mapped_column(Integer)
    hyper: Mapped[bool | None] = mapped_column(Boolean)
    flags = relationship("CpuFlag", cascade="all, delete, delete-orphan")

    def __init__(
        self,
        vendor=None,
        model=None,
        model_name=None,
        family=None,
        stepping=None,
        speed=None,
        processors=None,
        cores=None,
        sockets=None,
        flags=None,
    ):
        super().__init__()
        self.vendor = vendor
        self.model = model
        self.model_name = model_name
        self.family = family
        self.stepping = stepping
        self.speed = speed
        self.processors = processors
        self.cores = cores
        self.sockets = sockets
        if self.processors is not None and self.cores is not None and self.processors > self.cores:
            self.hyper = True
        else:
            self.hyper = False
        self.updateFlags(flags)

    def updateFlags(self, flags):
        if flags != None:
            for cpuflag in flags:
                new_flag = CpuFlag(flag=cpuflag)
                self.flags.append(new_flag)


class CpuFlag(DeclarativeMappedObject):
    __tablename__ = "cpu_flag"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    cpu_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("cpu.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    flag: Mapped[str | None] = mapped_column(String(255))

    def __init__(self, flag=None):
        super().__init__()
        self.flag = flag

    def __repr__(self):
        return self.flag

    @classmethod
    def by_flag(cls, flag):
        return cls.query.filter_by(flag=flag)


class Numa(DeclarativeMappedObject):
    __tablename__ = "numa"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    system = relationship(System, back_populates="numa")
    nodes: Mapped[int | None] = mapped_column(Integer)

    def __init__(self, nodes=None):
        super().__init__()
        self.nodes = nodes

    def __repr__(self):
        return str(self.nodes)


class DeviceClass(DeclarativeMappedObject):
    __tablename__ = "device_class"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    device_class: Mapped[str] = mapped_column(VARCHAR(24), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(TEXT)

    @classmethod
    def lazy_create(cls, device_class=None, **kwargs):
        """
        Like the normal lazy_create, but with special handling for
        device_class None -> "NONE".
        """
        if not device_class:
            device_class = "NONE"
        return super().lazy_create(device_class=device_class, **kwargs)

    def __init__(self, device_class=None, description=None):
        super().__init__()
        if not device_class:
            device_class = "NONE"
        self.device_class = device_class
        self.description = description

    def __repr__(self):
        return self.device_class


class Device(DeclarativeMappedObject):
    __tablename__ = "device"
    __table_args__ = (
        UniqueConstraint(
            "vendor_id",
            "device_id",
            "subsys_device_id",
            "subsys_vendor_id",
            "bus",
            "driver",
            "description",
            "device_class_id",
            "fw_version",
            name="device_uix_1",
        ),
        {"mysql_engine": "InnoDB"},
    )
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    vendor_id: Mapped[str | None] = mapped_column(String(4))
    device_id: Mapped[str | None] = mapped_column(String(4))
    subsys_device_id: Mapped[str | None] = mapped_column(String(4))
    subsys_vendor_id: Mapped[str | None] = mapped_column(String(4))
    bus: Mapped[str | None] = mapped_column(String(255))
    driver: Mapped[str | None] = mapped_column(String(255), index=True)
    description: Mapped[str | None] = mapped_column(String(255))
    device_class_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("device_class.id"), nullable=False
    )
    device_class = relationship(DeviceClass)
    date_added: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    systems = relationship(System, secondary=system_device_map, back_populates="devices")
    fw_version: Mapped[str | None] = mapped_column(Unicode(241))


Index("ix_device_pciid", Device.vendor_id, Device.device_id)


class Disk(DeclarativeMappedObject):
    __tablename__ = "disk"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    system_id: Mapped[int] = mapped_column(Integer, ForeignKey("system.id"), nullable=False)
    system = relationship(System, back_populates="disks")
    model: Mapped[str | None] = mapped_column(String(255))
    # sizes are in bytes
    size: Mapped[int | None] = mapped_column(BigInteger)
    sector_size: Mapped[int | None] = mapped_column(Integer)
    phys_sector_size: Mapped[int | None] = mapped_column(Integer)

    def __init__(self, size, sector_size, phys_sector_size, model=None):
        super().__init__()
        self.size = int(size)
        self.sector_size = int(sector_size)
        self.phys_sector_size = int(phys_sector_size)
        self.model = model

    def matches(self, other):
        """
        Accepts a dict of disk attributes and returns True if all the
        attributes of this disk match the other (regardless of database
        identity).
        """
        return (
            self.size == other["size"]
            and self.sector_size == other["sector_size"]
            and self.phys_sector_size == other["phys_sector_size"]
            and self.model == other["model"]
        )

    def __json__(self):
        return dict(
            model=self.model,
            size=self.size,
            sector_size=self.sector_size,
            phys_sector_size=self.phys_sector_size,
        )


class PowerType(DeclarativeMappedObject):
    __tablename__ = "power_type"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    def __init__(self, name):
        super().__init__()
        self.name = name

    @classmethod
    def get_all(cls):
        """
        Apc, wti, etc..
        """
        all_types = cls.query
        return [(0, "None")] + [(type.id, type.name) for type in all_types]

    @classmethod
    def by_name(cls, name):
        return cls.query.filter_by(name=name).one()

    @classmethod
    def list_by_name(cls, name, find_anywhere=False):
        if find_anywhere:
            q = cls.query.filter(PowerType.name.like("%%%s%%" % name))
        else:
            q = cls.query.filter(PowerType.name.like("%s%%" % name))
        return q

    def __json__(self):
        return dict(id=self.id, name=self.name)


class Power(DeclarativeMappedObject):
    __tablename__ = "power"
    __table_args__ = {"mysql_engine": "InnoDB"}
    # 5(seconds) was the default sleep time for commands in beaker-provision
    default_quiescent_period = 5
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    power_type_id: Mapped[int] = mapped_column(Integer, ForeignKey("power_type.id"), nullable=False)
    power_type = relationship(PowerType)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    system = relationship(System, back_populates="power")
    power_address: Mapped[str] = mapped_column(String(255), nullable=False)
    power_user: Mapped[str | None] = mapped_column(String(255))
    power_passwd: Mapped[str | None] = mapped_column(String(255))
    power_id: Mapped[str | None] = mapped_column(String(255))
    power_quiescent_period: Mapped[int] = mapped_column(
        Integer, default=default_quiescent_period, nullable=False
    )

    def __json__(self):
        return {
            "power_type": self.power_type.name,
            "power_address": self.power_address,
            "power_user": self.power_user,
            "power_password": self.power_passwd,
            "power_id": self.power_id,
            "power_quiescent_period": self.power_quiescent_period,
            "possible_power_types": [t.name for t in PowerType.query.order_by(PowerType.name)],
        }

    @validates("power_address")
    def validate_power_address(self, key, power_address):
        if not power_address:
            raise ValueError("Power address is required")
        return power_address

    @validates("power_quiescent_period")
    def validate_quiescent_period(self, key, power_quiescent_period):
        if not power_quiescent_period >= 0:
            raise ValueError(
                "Quiescent period for power control must be greater than or equal to zero"
            )
        return power_quiescent_period

    @classmethod
    def empty_json(cls):
        """
        Returns the JSON representation of a default empty power config, to be
        used in the cases where a system's power config has not been
        initialized yet.
        """
        return {
            "power_type": None,
            "power_address": None,
            "power_user": None,
            "power_password": None,
            "power_id": None,
            "power_quiescent_period": cls.default_quiescent_period,
            "possible_power_types": [t.name for t in PowerType.query.order_by(PowerType.name)],
        }


# note model
class Note(DeclarativeMappedObject):
    __tablename__ = "note"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("tg_user.user_id"), index=True)
    user = relationship(User, back_populates="notes")
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    text: Mapped[str] = mapped_column(TEXT, nullable=False)
    deleted: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    system = relationship(System, back_populates="notes")

    def __init__(self, user=None, *, text):
        super().__init__()
        self.user = user
        self.text = text

    @validates("text")
    def validate_text(self, key, value):
        if not value:
            raise ValueError("Note text cannot be empty")
        return value

    @classmethod
    def all(cls):
        return cls.query

    def __json__(self):
        return {
            "id": self.id,
            "user": self.user,
            "created": self.created,
            "deleted": self.deleted,
            "text": self.text,
        }


class Key(DeclarativeMappedObject):
    __tablename__ = "key_"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    key_name: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    numeric: Mapped[bool | None] = mapped_column(Boolean, default=False)
    key_value_string = relationship(
        "Key_Value_String", back_populates="key", cascade="all, delete-orphan"
    )
    key_value_int = relationship(
        "Key_Value_Int", back_populates="key", cascade="all, delete-orphan"
    )

    # Obsoleted keys are ones which have been replaced by real, structured
    # columns on the system table (and its related tables). We disallow users
    # from searching on these keys in the web UI, to encourage them to migrate
    # to the structured columns instead (and to avoid the costly queries that
    # sometimes result).
    # * PCIID replaced by Device/Vendor_id
    obsoleted_keys = ["PCIID"]

    @classmethod
    def get_all_keys(cls):
        """
        This method's name is deceptive, it actually excludes "obsoleted" keys.
        """
        all_keys = cls.query.order_by(Key.key_name)
        return [key.key_name for key in all_keys if key.key_name not in cls.obsoleted_keys]

    @classmethod
    def by_name(cls, key_name):
        return cls.query.filter_by(key_name=key_name).one()

    @classmethod
    def list_by_name(cls, name, find_anywhere=False):
        """
        A class method that can be used to search keys
        based on the key_name
        """
        if find_anywhere:
            q = cls.query.filter(Key.key_name.like("%%%s%%" % name))
        else:
            q = cls.query.filter(Key.key_name.like("%s%%" % name))
        return q

    def __init__(self, key_name, numeric=False):
        super().__init__()
        self.key_name = key_name
        self.numeric = numeric

    def __repr__(self):
        return "%s" % self.key_name


# key_value model
class Key_Value_String(DeclarativeMappedObject):
    __tablename__ = "key_value_string"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    system = relationship(System, back_populates="key_values_string")
    key_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("key_.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    key = relationship(Key, back_populates="key_value_string")
    key_value: Mapped[str] = mapped_column(TEXT, nullable=False)

    key_type = "string"

    def __init__(self, key, key_value, system=None):
        super().__init__()
        self.system = system
        self.key = key
        self.key_value = key_value

    def __repr__(self):
        return "%s %s" % (self.key, self.key_value)

    @classmethod
    def by_key_value(cls, system, key, value):
        return cls.query.filter(
            and_(
                Key_Value_String.key == key,
                Key_Value_String.key_value == value,
                Key_Value_String.system == system,
            )
        ).one()


class Key_Value_Int(DeclarativeMappedObject):
    __tablename__ = "key_value_int"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    system_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("system.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    system = relationship(System, back_populates="key_values_int")
    key_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("key_.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    key = relationship(Key, back_populates="key_value_int")
    key_value: Mapped[int] = mapped_column(Integer, nullable=False)

    key_type = "int"

    def __init__(self, key, key_value, system=None):
        super().__init__()
        self.system = system
        self.key = key
        self.key_value = key_value

    def __repr__(self):
        return "%s %s" % (self.key, self.key_value)

    @classmethod
    def by_key_value(cls, system, key, value):
        return cls.query.filter(
            and_(
                Key_Value_Int.key == key,
                Key_Value_Int.key_value == value,
                Key_Value_Int.system == system,
            )
        ).one()
