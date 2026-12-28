# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import isodate
import six
from flask import jsonify
from sqlalchemy.orm import contains_eager

from bkr.server.app import app
from bkr.server.flask_util import (
    json_collection,
    render_tg_template,
    request_wants_json,
)
from bkr.server.model import (
    Job,
    LabController,
    Recipe,
    RecipeResource,
    RecipeSet,
    RecipeTask,
    VirtResource,
    Watchdog,
)
from bkr.server.util import url


def _serialize_openstack_instance(resource):
    if not isinstance(resource, VirtResource):
        return None
    return {
        'id': six.text_type(resource.instance_id),
        'floating_ip': six.text_type(resource.floating_ip),
        'url': resource.href,
    }


def _serialize_watchdog(watchdog):
    recipe = watchdog.recipe
    resource = recipe.resource
    lab_controller = recipe.recipeset.lab_controller
    task = watchdog.recipetask
    kill_time = watchdog.kill_time.replace(microsecond=0, tzinfo=isodate.UTC)
    return {
        'id': watchdog.id,
        'job_id': recipe.recipeset.job_id,
        'recipe_id': recipe.id,
        'system': resource.fqdn if resource else None,
        'system_type': resource.type if resource else None,
        'openstack_instance': _serialize_openstack_instance(resource),
        'lab_controller': lab_controller.fqdn if lab_controller else None,
        'task': task.name if task else None,
        'task_id': task.task_id if task else None,
        'kill_time': isodate.datetime_isoformat(kill_time),
    }


def list_watchdogs():
    """Return one page of active watchdogs, filtered and sorted by the query string."""
    query = (
        Watchdog.by_status(status=u'active')
        .join(RecipeSet.job)
        .outerjoin(RecipeSet.lab_controller)
        .outerjoin(Recipe.resource)
        .outerjoin(Watchdog.recipetask)
        .options(
            contains_eager(Watchdog.recipe),
            contains_eager(Watchdog.recipe, Recipe.recipeset),
            contains_eager(Watchdog.recipe, Recipe.recipeset, RecipeSet.lab_controller),
            contains_eager(Watchdog.recipe, Recipe.resource),
            contains_eager(Watchdog.recipetask),
        )
        .order_by(Job.id, Recipe.id)
    )
    result = json_collection(query, columns={
        'id': Watchdog.id,
        'job_id': Job.id,
        'recipe_id': Recipe.id,
        'system': RecipeResource.fqdn,
        'lab_controller': LabController.fqdn,
        'task': RecipeTask.name,
        'kill_time': Watchdog.kill_time,
    })
    result['entries'] = [_serialize_watchdog(watchdog) for watchdog in result['entries']]
    return result


@app.route('/watchdogs/', methods=['GET'], strict_slashes=False)
def get_watchdogs():
    result = list_watchdogs()
    if six.PY3 or request_wants_json():
        return jsonify(result)
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Watchdogs',
        'grid_collection_type': 'Watchdogs',
        'grid_collection_data': result,
        'grid_collection_url': url('/watchdogs/'),
        'grid_view_type': 'WatchdogsView',
    })
