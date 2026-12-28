
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.server import identity
from bkr.server.app import app
from bkr.server.flask_util import auth_required, render_tg_template
from bkr.server.util import url


def render_tasks_page(tasks):
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': 'Tasks Library',
        'grid_collection_type': 'TaskLibrary',
        'grid_collection_data': tasks,
        'grid_collection_url': url('/tasks'),
        'grid_view_type': 'TasksView',
    })


def render_task_page(task):
    user = identity.current.user
    return render_tg_template('bkr.server.templates.task', {
        'task': dict(task.to_dict(), can_disable=bool(user and user.is_admin())),
        'url': url('/tasks/%s' % task.id),
    })


@app.route('/tasks/new', methods=['GET'])
@auth_required
def new_task_page():
    return render_tg_template('bkr.server.templates.task_upload', {
        'title': u'New Task',
    })
