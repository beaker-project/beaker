# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from collections.abc import Generator
from contextlib import contextmanager

from MySQLdb.constants import ER
from sqlalchemy import MetaData, create_engine
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, scoped_session, sessionmaker

metadata = MetaData()

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        from bkr.server.app import app

        engine_args = {}
        for key, value in app.config.items():
            if "sqlalchemy" in key:
                engine_args[key.rsplit(".", 1)[-1]] = value
        dburi = engine_args.pop("dburi")
        _engine = create_engine(dburi, future=True, **engine_args)
    return _engine


class BeakerSession(Session):
    def get_bind(self, *args, **kwargs):
        return self.bind or get_engine()


session = scoped_session(
    sessionmaker(class_=BeakerSession, autoflush=False, expire_on_commit=False)
)


type AnySession = Session | scoped_session[BeakerSession]


def is_duplicate_error(error: IntegrityError) -> bool:
    """Return True if the row breaks a unique constraint."""
    return error.orig is not None and error.orig.args[0] == ER.DUP_ENTRY


@contextmanager
def raise_on_duplicate(error: Exception) -> Generator[None]:
    """Raise the given error if a row breaks a unique constraint."""
    try:
        yield
    except IntegrityError as integrity_error:
        if not is_duplicate_error(integrity_error):
            raise
        raise error from integrity_error


def is_referenced_error(error: IntegrityError) -> bool:
    """Return True if other rows still point at the deleted row."""
    return error.orig is not None and error.orig.args[0] == ER.ROW_IS_REFERENCED_2


def get_error_message(error: DBAPIError) -> str:
    """Return the message from the database, without the statement and its parameters."""
    return str(error.orig.args[-1]) if error.orig is not None else ""


def query_with_lockmode(query, mode):
    if not mode:
        return query
    if mode == "read":
        return query.with_for_update(read=True)
    if mode == "update_nowait":
        return query.with_for_update(nowait=True)
    return query.with_for_update()
