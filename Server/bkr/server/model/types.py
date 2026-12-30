
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
Database type definitions.
"""

import uuid
import netaddr
from sqlalchemy.types import TypeDecorator, BINARY, BigInteger
from bkr.server.enum import DeclEnum

class TaskStatus(DeclEnum):

    symbols = [
        ('new',        'New',        dict(severity=10, finished=False, queued=True)),
        ('processed',  'Processed',  dict(severity=20, finished=False, queued=True)),
        ('queued',     'Queued',     dict(severity=30, finished=False, queued=True)),
        ('scheduled',  'Scheduled',  dict(severity=40, finished=False, queued=True)),
        # Waiting, Running, and Installing are transient states.  It will never be final.
        #  But having it the lowest Severity will show a job as 
        #  Running until it finishes with either Completed, Cancelled or 
        #  Aborted.
        ('waiting',    'Waiting',    dict(severity=7, finished=False, queued=False)),
        ('installing', 'Installing', dict(severity=6, finished=False, queued=False)),
        ('running',    'Running',    dict(severity=5, finished=False, queued=False)),
        ('reserved',   'Reserved',   dict(severity=45, finished=False, queued=False)),
        ('completed',  'Completed',  dict(severity=70, finished=True, queued=False)),
        ('cancelled',  'Cancelled',  dict(severity=60, finished=True, queued=False)),
        ('aborted',    'Aborted',    dict(severity=50, finished=True, queued=False)),
    ]

    @classmethod
    def max(cls):
        return max(cls, key=lambda s: s.severity)

class CommandStatus(DeclEnum):

    symbols = [
        ('queued',    'Queued',    dict(finished=False)),
        ('running',   'Running',   dict(finished=False)),
        ('completed', 'Completed', dict(finished=True)),
        ('failed',    'Failed',    dict(finished=True)),
        ('aborted',   'Aborted',   dict(finished=True)),
    ]

class TaskResult(DeclEnum):

    symbols = [
        ('new',   'New',   dict(severity=10)),
        ('pass_', 'Pass',  dict(severity=20)),
        ('warn',  'Warn',  dict(severity=30)),
        ('fail',  'Fail',  dict(severity=40)),
        ('panic', 'Panic', dict(severity=50)),
        ('none',  'None',  dict(severity=15)),
        ('skip',  'Skip',  dict(severity=16)),
    ]

    @classmethod
    def min(cls):
        return min(cls, key=lambda r: r.severity)

class TaskPriority(DeclEnum):

    symbols = [
        ('low',    'Low',    dict()),
        ('medium', 'Medium', dict()),
        ('normal', 'Normal', dict()),
        ('high',   'High',   dict()),
        ('urgent', 'Urgent', dict()),
    ]

    @classmethod
    def default_priority(cls):
        return cls.normal

class SystemStatus(DeclEnum):

    # Changing a system from a "bad" status to a "good" status will cause its 
    # status_reason to be cleared, see 
    # bkr.server.controller_utilities._SystemSaveFormHandler

    symbols = [
        ('automated', 'Automated', dict(bad=False)),
        ('broken',    'Broken',    dict(bad=True)),
        ('manual',    'Manual',    dict(bad=False)),
        ('removed',   'Removed',   dict(bad=True)),
    ]

class SystemSchedulerStatus(DeclEnum):

    symbols = [
        ('idle',     'Idle',     dict()),
        ('pending',  'Pending',  dict()),
        ('reserved', 'Reserved', dict()),
    ]

class SystemType(DeclEnum):

    symbols = [
        ('laptop',    'Laptop',    dict()),
        ('machine',   'Machine',   dict()),
        ('prototype', 'Prototype', dict()),
        ('resource',  'Resource',  dict()),
    ]


class ReleaseAction(DeclEnum):

    symbols = [
        ('power_off',   'PowerOff',    dict()),
        ('leave_on',    'LeaveOn',     dict()),
        ('reprovision', 'ReProvision', dict()),
    ]

class ImageType(DeclEnum):

    symbols = [
        ('kernel', 'kernel', dict()),
        ('initrd', 'initrd', dict()),
        ('live', 'live', dict()),
        ('uimage', 'uimage', dict()),
        ('uinitrd', 'uinitrd', dict())
    ]

class ResourceType(DeclEnum):
    """Type discriminator for RecipeResource classes."""
    symbols = [
        ('system', 'system', dict()),
        ('virt',   'virt',   dict()),
        ('guest',  'guest',  dict()),
    ]

class RecipeVirtStatus(DeclEnum):

    symbols = [
        ('possible',    'Possible',    dict()),
        ('precluded',   'Precluded',   dict()),
        ('succeeded',   'Succeeded',   dict()),
        ('skipped',     'Skipped',     dict()),
        ('failed',      'Failed',      dict()),
    ]

class SystemPermission(DeclEnum):

    symbols = [
        ('view',           'view',           dict(label='View')),
        ('view_power',     'view_power',     dict(label='View power settings')),
        ('edit_policy',    'edit_policy',    dict(label='Edit this policy')),
        ('edit_system',    'edit_system',    dict(label='Edit system details')),
        ('loan_any',       'loan_any',       dict(label='Loan to anyone')),
        ('loan_self',      'loan_self',      dict(label='Loan to self')),
        ('control_system', 'control_system', dict(label='Control power')),
        ('reserve',        'reserve',        dict(label='Reserve')),
    ]

class GroupMembershipType(DeclEnum):

    symbols = [
        ('normal',   'normal',   dict(label='Normal')),
        ('ldap',     'ldap',     dict(label='LDAP')),
        ('inverted', 'inverted', dict(label='Inverted')),
    ]

class RecipeReservationCondition(DeclEnum):
    symbols = [
        ('onabort', 'onabort', dict()),
        ('onfail',  'onfail',  dict()),
        ('onwarn',  'onwarn',  dict()),
        ('always',  'always',  dict()),
    ]

class UUID(TypeDecorator):
    """
    Database type for storing UUIDs as BINARY(16).
    """
    impl = BINARY
    cache_ok = True

    def __init__(self):
        super(UUID, self).__init__(length=16)

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        if isinstance(value, uuid.UUID):
            return value.bytes
        raise TypeError('Expected UUID but got %r' % value)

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
    word_fmt = '%02x'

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
