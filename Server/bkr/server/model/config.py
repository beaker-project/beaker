# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


from collections.abc import Sequence
from datetime import datetime
from operator import attrgetter
from typing import TYPE_CHECKING

from sqlalchemy import TEXT, Boolean, DateTime, ForeignKey, Integer, Unicode
from sqlalchemy.orm import Mapped, mapped_column, relationship

from bkr.common.helpers import utcnow
from bkr.server.core.errors import InvalidError, NotFoundError

from .base import AggregateRoot, DeclarativeMappedObject

if TYPE_CHECKING:
    from .identity import User


_MAX_INT = 2**31 - 1
_MAX_TEXT_BYTES = 2**16 - 1


class ConfigItem(AggregateRoot, DeclarativeMappedObject):
    __tablename__ = "config_item"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Unicode(255), unique=True, nullable=True)
    description: Mapped[str | None] = mapped_column(Unicode(255))
    numeric: Mapped[bool | None] = mapped_column(Boolean, default=False)
    readonly: Mapped[bool | None] = mapped_column(Boolean, default=False)

    int_values: Mapped[list["ConfigValueInt"]] = relationship(
        back_populates="config_item",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ConfigValueInt.id",
    )
    string_values: Mapped[list["ConfigValueString"]] = relationship(
        back_populates="config_item",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ConfigValueString.id",
    )

    @classmethod
    def lazy_create(cls, name, description, numeric):
        return super().lazy_create(
            name=name, _extra_attrs=dict(description=description, numeric=numeric)
        )

    @property
    def value_class(self) -> "type[ConfigValueInt] | type[ConfigValueString]":
        if self.numeric:
            return ConfigValueInt
        return ConfigValueString

    def set_value(
        self, value: int | str | None, user: "User", valid_from: datetime | None = None
    ) -> "ConfigValueInt | ConfigValueString":
        """Set the value from now on, or from the given time, and return it."""
        self._require_writable()
        self._require_valid(value)
        if valid_from is not None and valid_from < utcnow():
            raise InvalidError("valid_from_at is in the past")
        new_value = self.value_class(value, user, valid_from)
        if isinstance(new_value, ConfigValueInt):
            self.int_values.append(new_value)
        else:
            self.string_values.append(new_value)
        return new_value

    def remove_value(self, value_id: int) -> None:
        """Remove a value which is not in effect yet."""
        value = next((value for value in self._values if value.id == value_id), None)
        if value is None:
            raise NotFoundError("Setting %s has no value with id %s" % (self.name, value_id))
        self._require_writable()
        if value.valid_from <= utcnow():
            raise InvalidError("Cannot delete a value of %s which is already in effect" % self.name)
        if isinstance(value, ConfigValueInt):
            self.int_values.remove(value)
        else:
            self.string_values.remove(value)

    def _require_writable(self) -> None:
        if self.readonly:
            raise InvalidError("Setting %s is read-only" % self.name)

    def _require_valid(self, value: int | str | None) -> None:
        if value is None:
            return
        if self.numeric:
            if not isinstance(value, int) or abs(value) > _MAX_INT:
                raise InvalidError(
                    "Value of %s must be an integer between %s and %s"
                    % (self.name, -_MAX_INT, _MAX_INT)
                )
        elif not isinstance(value, str):
            raise InvalidError("Value of %s must be a string" % self.name)
        elif len(value.encode("utf8")) > _MAX_TEXT_BYTES:
            raise InvalidError(
                "Value of %s must be at most %s bytes" % (self.name, _MAX_TEXT_BYTES)
            )

    @property
    def _values(self) -> "Sequence[ConfigValueInt | ConfigValueString]":
        return self.int_values if self.numeric else self.string_values

    def current_value(self, default: int | str | None = None) -> int | str | None:
        """Return the value which is in effect now, or the default if it was never set."""
        now = utcnow()
        past = [value for value in self._values if value.valid_from <= now]
        return sorted(past, key=attrgetter("valid_from"))[-1].value if past else default

    def next_value(self) -> "ConfigValueInt | ConfigValueString | None":
        """Return the first value which is not in effect yet, or None."""
        now = utcnow()
        future = [value for value in self._values if value.valid_from > now]
        return min(future, key=attrgetter("valid_from"), default=None)


class ConfigValueString(DeclarativeMappedObject):
    __tablename__ = "config_value_string"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    config_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("config_item.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    config_item = relationship(ConfigItem, back_populates="string_values")
    modified: Mapped[datetime] = mapped_column(DateTime, nullable=True, default=utcnow)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("tg_user.user_id"), nullable=False)
    user = relationship("User", back_populates="config_values_string")
    valid_from: Mapped[datetime] = mapped_column(DateTime, nullable=True, default=utcnow)
    value: Mapped[str | None] = mapped_column(TEXT, nullable=True)

    def __init__(self, value, user, valid_from=None):
        super().__init__()
        self.value = value
        self.user = user
        if valid_from:
            self.valid_from = valid_from


class ConfigValueInt(DeclarativeMappedObject):
    __tablename__ = "config_value_int"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    config_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("config_item.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    config_item = relationship(ConfigItem, back_populates="int_values")
    modified: Mapped[datetime] = mapped_column(DateTime, nullable=True, default=utcnow)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("tg_user.user_id"), nullable=False)
    user = relationship("User", back_populates="config_values_int")
    valid_from: Mapped[datetime] = mapped_column(DateTime, nullable=True, default=utcnow)
    value: Mapped[int | None] = mapped_column(Integer, nullable=True)

    def __init__(self, value, user, valid_from=None):
        super().__init__()
        self.value = value
        self.user = user
        if valid_from:
            self.valid_from = valid_from
