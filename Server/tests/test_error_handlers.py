# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.exc import DataError, IntegrityError

from bkr.server.app import app
from bkr.server.flask_util import handle_data_error, handle_integrity_error


def test_handle_data_error_logs_the_traceback(caplog):
    error = DataError("INSERT", {}, Exception(1406, "Data too long for column 'name'"))

    with app.test_request_context():
        try:
            raise error
        except DataError:
            response = handle_data_error(error)

    assert response.status_code == 400
    [record] = caplog.records
    assert record.exc_info is not None
    assert record.exc_info[1] is error


def test_handle_integrity_error_logs_a_deleted_object_which_is_in_use(caplog):
    error = IntegrityError("DELETE", {}, Exception(1451, "Cannot delete or update a parent row"))

    with app.test_request_context():
        try:
            raise error
        except IntegrityError:
            response = handle_integrity_error(error)

    assert response.status_code == 400
    [record] = caplog.records
    assert record.exc_info is not None
    assert record.exc_info[1] is error
