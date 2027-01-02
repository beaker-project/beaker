# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""
Custom exceptions for Beaker
"""

from bkr.common.bexceptions import BX, BeakerException


class NoChangeException(BeakerException):
    """This is raised when we want to signal we are doing a NOP"""


class StaleTaskStatusException(ValueError):
    """
    Raised when attempting to update the status of a task which was changed
    concurrently by another transaction.
    """


class StaleCommandStatusException(ValueError):
    """
    Raised when attempting to update the status of a command which was changed
    concurrently by another transaction.
    """


class StaleSystemUserException(BX):
    """
    Raised when attempting to update the user of a system, whilst
    the system user has already changed from what was expected.

    """


class InsufficientSystemPermissions(BX):
    """
    Raised when systems permissions available to a
    user are not sufficient.

    """


class DatabaseLookupError(LookupError):
    """
    Raised when attempting to look up a database entity
    which does not exist
    """
