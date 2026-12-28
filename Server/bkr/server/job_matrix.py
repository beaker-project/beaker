
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import request

from bkr.server.api.job_matrix import list_job_whiteboards
from bkr.server.app import app
from bkr.server.flask_util import render_tg_template


@app.route('/matrix/', methods=['GET'])
def job_matrix_page():
    return render_tg_template('bkr.server.templates.job_matrix', {
        'title': u'Job Matrix Report',
        'whiteboards': list_job_whiteboards(request.args.get('filter'))['entries'],
    })
