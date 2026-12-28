
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect, request

from bkr.server.app import app
from bkr.server.CSV_import_export import csv_types
from bkr.server.flask_util import NotFound404, auth_required, render_tg_template
from bkr.server.util import absolute_url


@app.route('/csv/', methods=['GET'])
@auth_required
def csv_export_page():
    return render_tg_template('bkr.server.templates.csv_export', {
        'title': u'CSV Export',
        'csv_type': request.args.get('csv_type', u'system'),
    })


@app.route('/csv/action_export', methods=['GET'])
def redirect_to_csv_export():
    csv_type = request.args.get('csv_type')
    if csv_type not in csv_types:
        raise NotFound404('CSV type %s does not exist' % csv_type)
    return redirect(absolute_url('/csv-exports/%s' % csv_type))
