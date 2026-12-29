
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import lxml.etree
import six
from flask import Response, redirect, request

from bkr.common.bexceptions import BeakerException
from bkr.server.app import app
from bkr.server.flask_util import NotFound404, stringbool
from bkr.server.model import TaskBase
from bkr.server.util import absolute_url


@app.route('/to_xml', methods=['GET'])
def get_task_xml():
    """
    Return a job, recipe set, recipe or task as XML, for downloading.

    :queryparam string taskid: Task specification, for example `J:123`.
    :queryparam boolean to_screen: Return plain text, not a file to download.
    :status 404: The task does not exist.
    """
    taskid = request.args.get('taskid', '')
    try:
        task = TaskBase.get_by_t_id(taskid)
    except (BeakerException, ValueError):
        message = u'Invalid Task: %s' % taskid
        if six.PY3:
            raise NotFound404(message)
        response = redirect(absolute_url('/'))
        response.set_cookie('tg_flash', message)
        return response
    xml = lxml.etree.tostring(task.to_xml(), pretty_print=True, encoding='utf8')
    if request.args.get('to_screen', type=stringbool, default=False):
        return Response(xml, content_type='text/plain; charset=utf-8')
    response = Response(xml, content_type='text/xml; charset=utf-8')
    response.headers['Content-Disposition'] = 'attachment; filename=%s.xml' % task.t_id
    return response
