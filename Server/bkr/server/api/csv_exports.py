# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import Response

from bkr.server.app import app
from bkr.server.CSV_import_export import csv_types, export_csv
from bkr.server.flask_util import NotFound404, auth_required


@app.route("/csv-exports/<csv_type>", methods=["GET"])
@auth_required
def get_csv_export(csv_type):
    if csv_type not in csv_types:
        raise NotFound404("CSV type %s does not exist" % csv_type)
    response = Response(export_csv(csv_type), mimetype="text/csv")
    response.headers["Content-Disposition"] = 'attachment; filename="%s.csv"' % csv_type
    return response
