# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import itertools
import threading
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from typing import TYPE_CHECKING

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from werkzeug.serving import make_server
from werkzeug.test import run_wsgi_app

from bkr.server import database

if TYPE_CHECKING:
    from _typeshed.wsgi import StartResponse, WSGIApplication, WSGIEnvironment
    from MySQLdb.connections import Connection
    from MySQLdb.cursors import Cursor

_names = itertools.count()
_one_request = threading.Lock()


class SavepointConnection:
    """Driver connection whose transactions are savepoints in the transaction of the test"""

    def __init__(self, connection: "Connection") -> None:
        self._connection = connection
        self._savepoint: str | None = None

    def __getattr__(self, name: str) -> object:
        return getattr(self._connection, name)

    def cursor(self, *args: type["Cursor"]) -> "Cursor":
        if self._savepoint is None:
            self._savepoint = f"test_{next(_names)}"
            self._connection.query(f"SAVEPOINT {self._savepoint}")
        return self._connection.cursor(*args)

    def commit(self) -> None:
        if self._savepoint is not None:
            self._connection.query(f"RELEASE SAVEPOINT {self._savepoint}")
            self._savepoint = None

    def rollback(self) -> None:
        if self._savepoint is not None:
            self._connection.query(f"ROLLBACK TO SAVEPOINT {self._savepoint}")
            self.commit()

    def close(self) -> None:
        self.rollback()


@contextmanager
def rolled_back_database() -> Generator[None]:
    """Give the test and the server one connection, and roll back everything they write"""
    real_engine = database.get_engine()
    database.session.remove()
    with real_engine.connect() as connection:
        driver_connection = connection.connection.driver_connection
        driver_connection.query("START TRANSACTION")
        database._engine = create_engine(
            real_engine.url,
            creator=lambda: SavepointConnection(driver_connection),
            poolclass=NullPool,
        )
        try:
            yield
        finally:
            database.session.remove()
            database._engine = real_engine
            driver_connection.rollback()


def _one_request_at_a_time(application: "WSGIApplication") -> "WSGIApplication":
    def run(environ: "WSGIEnvironment", start_response: "StartResponse") -> Iterable[bytes]:
        with _one_request:
            body, status, headers = run_wsgi_app(application, environ, buffered=True)
            start_response(status, list(headers))
            return body

    return run


@contextmanager
def server_in_thread() -> Generator[int]:
    """Run the server in this process, so that it can use the connection of the test"""
    from bkr.server.wsgi import application

    server = make_server("localhost", 0, _one_request_at_a_time(application), threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        thread.join()
