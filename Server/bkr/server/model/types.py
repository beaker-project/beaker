# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
Database type definitions.
"""

import uuid

import netaddr
from sqlalchemy.types import BINARY, BigInteger, TypeDecorator

from bkr.server.enum import DeclEnum


class TaskStatus(DeclEnum):
    new = "New", 10, False, True
    processed = "Processed", 20, False, True
    queued = "Queued", 30, False, True
    scheduled = "Scheduled", 40, False, True
    # Waiting, Running, and Installing are transient states.  It will never be final.
    #  But having it the lowest Severity will show a job as
    #  Running until it finishes with either Completed, Cancelled or
    #  Aborted.
    waiting = "Waiting", 7, False, False
    installing = "Installing", 6, False, False
    running = "Running", 5, False, False
    reserved = "Reserved", 45, False, False
    completed = "Completed", 70, True, False
    cancelled = "Cancelled", 60, True, False
    aborted = "Aborted", 50, True, False

    severity: int
    finished: bool
    is_queued: bool

    def __new__(cls, value, severity, finished, is_queued):
        member = object.__new__(cls)
        member._value_ = value
        member.severity = severity
        member.finished = finished
        member.is_queued = is_queued
        return member

    @classmethod
    def max(cls):
        return max(cls, key=lambda s: s.severity)


class CommandStatus(DeclEnum):
    queued = "Queued", False
    running = "Running", False
    completed = "Completed", True
    failed = "Failed", True
    aborted = "Aborted", True

    finished: bool

    def __new__(cls, value, finished):
        member = object.__new__(cls)
        member._value_ = value
        member.finished = finished
        return member


class TaskResult(DeclEnum):
    new = "New", 10
    pass_ = "Pass", 20
    warn = "Warn", 30
    fail = "Fail", 40
    panic = "Panic", 50
    none = "None", 15
    skip = "Skip", 16

    severity: int

    def __new__(cls, value, severity):
        member = object.__new__(cls)
        member._value_ = value
        member.severity = severity
        return member

    @classmethod
    def min(cls):
        return min(cls, key=lambda r: r.severity)


class TaskPriority(DeclEnum):
    low = "Low"
    medium = "Medium"
    normal = "Normal"
    high = "High"
    urgent = "Urgent"

    @classmethod
    def default_priority(cls):
        return cls.normal


class SystemStatus(DeclEnum):
    # Changing a system from a "bad" status to a "good" status will cause its
    # status_reason to be cleared, see
    # bkr.server.controller_utilities._SystemSaveFormHandler

    automated = "Automated", False
    broken = "Broken", True
    manual = "Manual", False
    removed = "Removed", True

    bad: bool

    def __new__(cls, value, bad):
        member = object.__new__(cls)
        member._value_ = value
        member.bad = bad
        return member


class SystemSchedulerStatus(DeclEnum):
    idle = "Idle"
    pending = "Pending"
    reserved = "Reserved"


class SystemType(DeclEnum):
    laptop = "Laptop"
    machine = "Machine"
    prototype = "Prototype"
    resource = "Resource"


class ReleaseAction(DeclEnum):
    power_off = "PowerOff"
    leave_on = "LeaveOn"
    reprovision = "ReProvision"


class ImageType(DeclEnum):
    kernel = "kernel"
    initrd = "initrd"
    live = "live"
    uimage = "uimage"
    uinitrd = "uinitrd"


class ResourceType(DeclEnum):
    """Type discriminator for RecipeResource classes."""

    system = "system"
    virt = "virt"
    guest = "guest"


class RecipeVirtStatus(DeclEnum):
    possible = "Possible"
    precluded = "Precluded"
    succeeded = "Succeeded"
    skipped = "Skipped"
    failed = "Failed"


class SystemPermission(DeclEnum):
    view = "view", "View"
    view_power = "view_power", "View power settings"
    edit_policy = "edit_policy", "Edit this policy"
    edit_system = "edit_system", "Edit system details"
    loan_any = "loan_any", "Loan to anyone"
    loan_self = "loan_self", "Loan to self"
    control_system = "control_system", "Control power"
    reserve = "reserve", "Reserve"

    label: str

    def __new__(cls, value, label):
        member = object.__new__(cls)
        member._value_ = value
        member.label = label
        return member


class GroupMembershipType(DeclEnum):
    normal = "normal", "Normal"
    ldap = "ldap", "LDAP"
    inverted = "inverted", "Inverted"

    label: str

    def __new__(cls, value, label):
        member = object.__new__(cls)
        member._value_ = value
        member.label = label
        return member


class RecipeReservationCondition(DeclEnum):
    onabort = "onabort"
    onfail = "onfail"
    onwarn = "onwarn"
    always = "always"


class UUID(TypeDecorator):
    """
    Database type for storing UUIDs as BINARY(16).
    """

    impl = BINARY
    cache_ok = True

    def __init__(self):
        super().__init__(length=16)

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        if isinstance(value, uuid.UUID):
            return value.bytes
        raise TypeError("Expected UUID but got %r" % value)

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        return uuid.UUID(bytes=value)

    def is_mutable(self):
        return False


# A netaddr "dialect" for formatting MAC addresses... this is the most common
# format, and is expected by virt-install, so I'm not sure why netaddr doesn't
# ship with it...
class mac_unix_padded_dialect(netaddr.mac_unix):
    word_fmt = "%02x"


class MACAddress(TypeDecorator):
    """
    Database type for MAC (EUI) addresses. Stores them as raw integers, which
    lets us do arithmetic on them in the database.
    """

    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        if isinstance(value, netaddr.EUI):
            return int(value)
        return int(netaddr.EUI(value))

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        return netaddr.EUI(value, dialect=mac_unix_padded_dialect)


class IPAddress(TypeDecorator):
    """
    Database type for IP addresses. Stores them as raw integers, which
    lets us do arithmetic on them in the database.
    """

    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        if isinstance(value, netaddr.IPAddress):
            return int(value)
        return int(netaddr.IPAddress(value))

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        return netaddr.IPAddress(value)
