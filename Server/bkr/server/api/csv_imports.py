# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import io

from flask import jsonify, request

from bkr.server.app import app
from bkr.server.CSV_import_export import import_csv
from bkr.server.flask_util import (
    BadRequest400,
    UnsupportedMediaType415,
    admin_auth_required,
)


@app.route("/csv-imports", methods=["POST"])
@admin_auth_required
def post_csv_import():
    if request.mimetype != "text/csv":
        raise UnsupportedMediaType415("Request content type must be text/csv")
    data = request.get_data()
    try:
        text = data.decode("utf8")
    except UnicodeDecodeError:
        raise BadRequest400("CSV file must be encoded in UTF-8")
    csv_file = io.StringIO(text, newline="")
    return jsonify({"errors": import_csv(csv_file)})
