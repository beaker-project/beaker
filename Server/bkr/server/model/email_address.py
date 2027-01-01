# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from dataclasses import dataclass

from bkr.server.core.errors import InvalidError
from bkr.server.util import validate_email_address


@dataclass(frozen=True)
class EmailAddress:
    """An email address without surrounding whitespace."""

    address: str

    def __post_init__(self) -> None:
        try:
            address = validate_email_address(self.address)
        except ValueError as error:
            raise InvalidError("Invalid email address %r: %s" % (self.address, error))
        object.__setattr__(self, "address", address)
