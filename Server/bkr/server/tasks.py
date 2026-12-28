
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import request

from bkr.server import identity
from bkr.server.api.executed_tasks import get_id_filters, list_executed_tasks
from bkr.server.app import app
from bkr.server.database import session
from bkr.server.flask_util import auth_required, render_tg_template
from bkr.server.model import Arch, OSMajor, System
from bkr.server.search_redirects import redirect_to_search, search_term
from bkr.server.util import url

_SEARCH_FORM_FIELDS = {
    'distro': ('distro', 'contains'),
    'recipe_id': ('recipe_id', 'is'),
    'result': ('result', 'is'),
    'status': ('status', 'is'),
    'system': ('system', 'contains'),
    'task': ('name', 'is'),
    'version': ('version', 'is'),
    'whiteboard': ('whiteboard', 'is'),
}
_SEARCH_FORM_LOOKUPS = {
    'arch_id': ('arch', Arch.id, Arch.arch),
    'osmajor_id': ('osmajor', OSMajor.id, OSMajor.osmajor),
    'system_id': ('system', System.id, System.fqdn),
}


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


def _executed_tasks_search_form_terms():
    terms = [search_term(field, operation, request.args[name])
             for name, (field, operation) in _SEARCH_FORM_FIELDS.items()
             if request.args.get(name)]
    for name, (field, id_column, name_column) in _SEARCH_FORM_LOOKUPS.items():
        value = request.args.get(name, type=int)
        if value:
            found = session.query(name_column).filter(id_column == value).scalar()
            terms.append(search_term(field, 'is', found or request.args[name]))
    if request.args.get('is_failed'):
        terms.extend(search_term('result', 'is not', result)
                     for result in (u'New', u'Pass', u'None', u'Skip'))
    return sorted(terms)


def render_executed_tasks_page():
    filters = dict((name, ','.join(str(value) for value in ids))
                   for name, ids in get_id_filters().items())
    terms = _executed_tasks_search_form_terms()
    if terms:
        return redirect_to_search(terms, **filters)
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Executed Tasks',
        'grid_collection_type': 'ExecutedTasks',
        'grid_collection_data': list_executed_tasks(),
        'grid_collection_url': url('/tasks/executed', **filters),
        'grid_view_type': 'ExecutedTasksView',
    })
