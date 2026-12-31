# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


from datetime import datetime

from sqlalchemy import TEXT, Boolean, DateTime, ForeignKey, Integer, Unicode
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import and_

from bkr.common.helpers import utcnow
from bkr.server import identity
from bkr.server.bexceptions import BX
from bkr.server.database import session

from .base import DeclarativeMappedObject


class ConfigItem(DeclarativeMappedObject):
    __tablename__ = "config_item"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str | None] = mapped_column(Unicode(255), unique=True)
    description: Mapped[str | None] = mapped_column(Unicode(255))
    numeric: Mapped[bool | None] = mapped_column(Boolean, default=False)
    readonly: Mapped[bool | None] = mapped_column(Boolean, default=False)

    @classmethod
    def lazy_create(cls, name, description, numeric):
        return super().lazy_create(
            name=name, _extra_attrs=dict(description=description, numeric=numeric)
        )

    @classmethod
    def by_name(cls, name):
        return cls.query.filter_by(name=name).one()

    @classmethod
    def list_by_name(cls, name, find_anywhere=False):
        if find_anywhere:
            q = cls.query.filter(ConfigItem.name.like("%%%s%%" % name))
        else:
            q = cls.query.filter(ConfigItem.name.like("%s%%" % name))
        return q

    def _value_class(self):
        if self.numeric:
            return ConfigValueInt
        return ConfigValueString

    value_class = property(_value_class)

    def values(self):
        return self.value_class.query.filter(self.value_class.config_item_id == self.id)

    def current_value(self, default=None):
        v = (
            self.values()
            .filter(
                and_(
                    self.value_class.valid_from <= utcnow(),
                    self.value_class.config_item_id == self.id,
                )
            )
            .order_by(self.value_class.valid_from.desc())
            .first()
        )
        if v:
            return v.value
        return default

    def next_value(self):
        return (
            self.values()
            .filter(self.value_class.valid_from > utcnow())
            .order_by(self.value_class.valid_from.asc())
            .first()
        )

    def set(self, value, valid_from=None, user=None):
        if user is None:
            try:
                user = identity.current.user
            except AttributeError:
                raise BX("Settings may not be changed anonymously")
        if valid_from:
            if valid_from < utcnow():
                raise BX("%s is in the past" % valid_from)
        session.add(self.value_class(self, value, user, valid_from))


class ConfigValueString(DeclarativeMappedObject):
    __tablename__ = "config_value_string"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    config_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("config_item.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    config_item = relationship(ConfigItem)
    modified: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("tg_user.user_id"), nullable=False)
    user = relationship("User", back_populates="config_values_string")
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    value: Mapped[str | None] = mapped_column(TEXT, nullable=True)

    def __init__(self, config_item, value, user, valid_from=None):
        super().__init__()
        self.config_item = config_item
        self.value = value
        self.user = user
        if valid_from:
            self.valid_from = valid_from

    def __json__(self):
        return {
            "id": self.id,
            "value": self.value,
            "modified": self.modified,
            "valid_from": self.valid_from,
        }


class ConfigValueInt(DeclarativeMappedObject):
    __tablename__ = "config_value_int"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    config_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("config_item.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    config_item = relationship(ConfigItem)
    modified: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("tg_user.user_id"), nullable=False)
    user = relationship("User", back_populates="config_values_int")
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    value: Mapped[int | None] = mapped_column(Integer, nullable=True)

    def __init__(self, config_item, value, user, valid_from=None):
        super().__init__()
        self.config_item = config_item
        self.value = value
        self.user = user
        if valid_from:
            self.valid_from = valid_from

    def __json__(self):
        return {
            "id": self.id,
            "value": self.value,
            "modified": self.modified,
            "valid_from": self.valid_from,
        }
