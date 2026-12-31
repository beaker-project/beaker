# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later


class DomainError(Exception):
    """Base class for errors which are shown to the user."""


class NotFoundError(DomainError):
    """The object does not exist."""


class ForbiddenError(DomainError):
    """The user does not have permission for the change."""


class InvalidError(DomainError):
    """The change breaks a rule."""


class ConflictError(DomainError):
    """The object is already in a state which does not allow the change."""
