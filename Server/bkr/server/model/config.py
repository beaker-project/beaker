# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


from datetime import datetime

from sqlalchemy import TEXT, Boolean, DateTime, ForeignKey, Integer, Unicode
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import and_

from bkr.common.helpers import utcnow

from .base import DeclarativeMappedObject


class ConfigItem(DeclarativeMappedObject):
    __tablename__ = "config_item"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Unicode(255), unique=True, nullable=True)
    description: Mapped[str | None] = mapped_column(Unicode(255))
    numeric: Mapped[bool | None] = mapped_column(Boolean, default=False)
    readonly: Mapped[bool | None] = mapped_column(Boolean, default=False)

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
    modified: Mapped[datetime] = mapped_column(DateTime, nullable=True, default=utcnow)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("tg_user.user_id"), nullable=False)
    user = relationship("User", back_populates="config_values_string")
    valid_from: Mapped[datetime] = mapped_column(DateTime, nullable=True, default=utcnow)
    value: Mapped[str | None] = mapped_column(TEXT, nullable=True)

    def __init__(self, config_item, value, user, valid_from=None):
        super().__init__()
        self.config_item = config_item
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
    config_item = relationship(ConfigItem)
    modified: Mapped[datetime] = mapped_column(DateTime, nullable=True, default=utcnow)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("tg_user.user_id"), nullable=False)
    user = relationship("User", back_populates="config_values_int")
    valid_from: Mapped[datetime] = mapped_column(DateTime, nullable=True, default=utcnow)
    value: Mapped[int | None] = mapped_column(Integer, nullable=True)

    def __init__(self, config_item, value, user, valid_from=None):
        super().__init__()
        self.config_item = config_item
        self.value = value
        self.user = user
        if valid_from:
            self.valid_from = valid_from
