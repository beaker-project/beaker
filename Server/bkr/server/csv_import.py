
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect

from bkr.server import identity
from bkr.server.app import app
from bkr.server.flask_util import auth_required, render_tg_template
from bkr.server.util import absolute_url


@app.route('/csv/csv_import', methods=['GET'])
@auth_required
def csv_import_page():
    if not identity.current.user.is_admin():
        return redirect(absolute_url('/forbidden',
                                     reason=u'Not member of group: admin'))
    return render_tg_template('bkr.server.templates.csv_import', {
        'title': u'CSV Import',
    })
