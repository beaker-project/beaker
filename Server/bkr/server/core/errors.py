# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later


class DomainError(Exception):
    """Base class for errors which are shown to the user."""


class NotFoundError(DomainError):
    """The object does not exist."""


class InvalidError(DomainError):
    """The change breaks a rule."""
