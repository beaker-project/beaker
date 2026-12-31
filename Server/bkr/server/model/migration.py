# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import os.path
from datetime import datetime
from importlib.resources import files

from sqlalchemy import DateTime, Integer, Unicode
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.orm.exc import NoResultFound

from bkr.common.helpers import load_source, utcnow
from bkr.server.database import session

from .base import DeclarativeMappedObject

logger = logging.getLogger(__name__)


class DataMigration(DeclarativeMappedObject):
    """
    An online data migration which has already been completed on this database.
    Similar to the alembic_version table, when a data migration has been
    completed we add a row to this table with the name of the completed
    migration, so we know not to bother performing it again.
    """

    __tablename__ = "data_migration"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False, unique=True)
    finish_time: Mapped[datetime | None] = mapped_column(DateTime)

    @classmethod
    def all_names(cls):
        names = []
        for item in files("bkr.server").joinpath("data-migrations").iterdir():
            name, extension = os.path.splitext(item.name)
            if extension != ".py":
                continue
            names.append(name)
        return names

    @classmethod
    def all(cls):
        """
        Returns a list of all defined migrations, whether or not they have been
        applied to this database yet.
        """
        migrations = []
        for name in cls.all_names():
            try:
                migration = cls.query.filter(cls.name == name).one()
            except NoResultFound:
                migration = cls(name=name)
            migrations.append(migration)
        return migrations

    def __repr__(self):
        return "%s(name=%r)" % (self.__class__.__name__, self.name)

    @property
    def module(self):
        if not hasattr(self, "_module"):
            module_path = str(files("bkr.server").joinpath("data-migrations/%s.py" % self.name))
            logger.debug("Loading data migration %s from %s", self.name, module_path)
            self._module = load_source(self.name, module_path)
        return self._module

    def migrate_one_batch(self, engine):
        return self.module.migrate_one_batch(engine)

    @property
    def is_finished(self):
        return self.finish_time is not None

    def mark_as_finished(self):
        self.finish_time = utcnow()
        session.add(self)
        session.flush()
