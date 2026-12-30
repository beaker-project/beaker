# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


import enum
import re

from sqlalchemy.types import Enum


class DeclEnum(enum.Enum):
    """Base class for enumerations which are stored in the database by value."""

    def __str__(self):
        return self.value

    def __json__(self):
        return self.value

    @classmethod
    def from_string(cls, value):
        try:
            return cls(value)
        except ValueError:
            raise ValueError(
                "Invalid value for %s: %r is not one of %s"
                % (cls.__name__, value, ", ".join(cls.values()))
            )

    @classmethod
    def values(cls):
        return [member.value for member in cls]

    @classmethod
    def db_type(cls):
        # convert CamelCase to underscore_separated
        name = re.sub(".([A-Z])", lambda m: "_" + m.group(1).lower(), cls.__name__).lower()
        return Enum(cls, name=name, values_callable=lambda enum_class: enum_class.values())

    @classmethod
    def index(cls, symbol):
        return list(cls).index(symbol)

    @classmethod
    def by_index(cls, index):
        return list(cls)[index]
