# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import lxml.etree
import six
from flask import redirect, request
from sqlalchemy.exc import InvalidRequestError

from bkr.server.app import app
from bkr.server.flask_util import auth_required, render_tg_template
from bkr.server.model import Job, RecipeSet
from bkr.server.util import absolute_url


def _render_new_job_page(title, job_xml=None):
    return render_tg_template('bkr.server.templates.new_job', {
        'title': title,
        'job_xml': job_xml,
    })


def _redirect_with_message(message):
    response = redirect(absolute_url('/jobs/'))
    response.set_cookie('tg_flash', message)
    return response


@app.route('/jobs/new', methods=['GET'])
@auth_required
def new_job_page():
    return _render_new_job_page(u'New Job')


@app.route('/jobs/clone', methods=['GET'])
@auth_required
def clone_job_page():
    job_id = request.args.get('job_id')
    recipeset_id = request.args.get('recipeset_id')
    if job_id:
        try:
            xml = Job.by_id(job_id).to_xml(clone=True)
        except InvalidRequestError:
            return _redirect_with_message(u'Invalid job id %s' % job_id)
        title = u'Clone Job %s' % job_id
    elif recipeset_id:
        try:
            recipeset = RecipeSet.by_id(recipeset_id)
        except InvalidRequestError:
            return _redirect_with_message(u'Invalid recipeset id %s' % recipeset_id)
        xml = recipeset.to_xml(clone=True, include_enclosing_job=True)
        title = u'Clone Recipeset %s' % recipeset_id
    else:
        return redirect(absolute_url('/jobs/new'))
    return _render_new_job_page(
        title, lxml.etree.tostring(xml, pretty_print=True, encoding=six.text_type))
