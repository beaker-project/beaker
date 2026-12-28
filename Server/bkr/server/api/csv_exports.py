# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import Response

from bkr.server.app import app
from bkr.server.CSV_import_export import csv_types, export_csv
from bkr.server.flask_util import NotFound404, auth_required


@app.route('/csv-exports/<csv_type>', methods=['GET'])
@auth_required
def get_csv_export(csv_type):
    if csv_type not in csv_types:
        raise NotFound404('CSV type %s does not exist' % csv_type)
    response = Response(export_csv(csv_type), mimetype='text/csv')
    response.headers['Content-Disposition'] = 'attachment; filename="%s.csv"' % csv_type
    return response
