# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import re

import lxml.etree
from flask import Response, jsonify, request
from sqlalchemy import not_, or_
from sqlalchemy.orm import contains_eager, joinedload
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.api.recipes import serialize_task_counts
from bkr.server.api.systems import Related
from bkr.server.app import app
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    NotFound404,
    UnsupportedMediaType415,
    auth_required,
    json_collection,
    request_wants_json,
    stringbool,
)
from bkr.server.model import Group, Job, Product, RecipeSet, RetentionTag, User
from bkr.server.rpc.jobs import Jobs as JobsRPC
from bkr.server.util import absolute_url, parse_untrusted_xml

log = logging.getLogger(__name__)

_SEARCH_COLUMNS = {
    'J': Job.id,
    'id': Job.id,
    'whiteboard': Job.whiteboard,
    'group': (Related(Job.group.has), Group.group_name),
    'owner': User.user_name,
    'owner_email': User.email_address,
    'product': (Related(Job.product.has), Product.name),
    'retention_tag': RetentionTag.tag,
    'status': Job.status,
    'result': Job.result,
}

_SORT_COLUMNS = {
    'group': Group.group_name,
    'product': Product.name,
}

_search_field_pattern = re.compile(r'(?:^|\s)-?(?:%s):' % '|'.join(_SEARCH_COLUMNS))


def _serialize_job(job):
    user = identity.current.user
    is_finished = job.is_finished()
    return {
        'id': job.id,
        't_id': job.t_id,
        'whiteboard': job.whiteboard,
        'group': job.group.group_name if job.group else None,
        'owner': job.owner.user_name,
        'owner_email': job.owner.email_address,
        'product': job.product.name if job.product else None,
        'retention_tag': job.retention_tag.tag,
        'task_counts': serialize_task_counts(job),
        'is_dirty': job.is_dirty,
        'status': job.status,
        'result': job.result,
        'can_cancel': not is_finished and job.can_cancel(user),
        'can_delete': is_finished and job.can_delete(user),
    }


def list_jobs(*criteria):
    """Return one page of the jobs which match all the criteria.

    Deleted jobs are left out. A search without any field names finds the jobs
    with that text in their whiteboard.
    """
    query = (
        Job.query
        .join(Job.owner)
        .join(Job.retention_tag)
        .outerjoin(Job.group)
        .outerjoin(Job.product)
        .filter(not_(Job.is_deleted), *criteria)
        .options(
            contains_eager(Job.owner),
            contains_eager(Job.retention_tag),
            contains_eager(Job.group),
            contains_eager(Job.product),
            joinedload(Job.submitter),
        )
        .order_by(Job.id.desc())
    )
    text = request.args.get('q', '').strip()
    sort_columns = dict(_SEARCH_COLUMNS, **_SORT_COLUMNS)
    if text and not _search_field_pattern.search(text):
        query = query.filter(Job.whiteboard.contains(text))
        result = json_collection(query, extra_sort_columns=sort_columns, default_page_size=50)
        result['q'] = text
    else:
        result = json_collection(query, columns=_SEARCH_COLUMNS,
                                 extra_sort_columns=sort_columns, default_page_size=50)
    result['entries'] = [_serialize_job(job) for job in result['entries']]
    return result


def _jobs_response(title, *criteria):
    if request_wants_json():
        return jsonify(list_jobs(*criteria))
    from bkr.server.jobs import render_jobs_page
    return render_jobs_page(title, *criteria)


@app.route('/jobs/', methods=['GET'], strict_slashes=False)
def get_jobs():
    return _jobs_response('Jobs')


@app.route('/jobs/mine', methods=['GET'])
@auth_required
def get_my_jobs():
    user = identity.current.user
    return _jobs_response('My Jobs', or_(Job.owner == user, Job.submitter == user))


@app.route('/jobs/mygroups', methods=['GET'])
@auth_required
def get_my_group_jobs():
    group_ids = [group.group_id for group in identity.current.user.groups]
    return _jobs_response('My Group Jobs', Job.group_id.in_(group_ids))


def _get_schema_errors(xmljob):
    schema = lxml.etree.RelaxNG(JobsRPC.job_schema_doc)
    if schema.validate(xmljob):
        return []
    return [
        {'line': error.line, 'column': error.column, 'message': error.message}
        for error in schema.error_log
    ]


@app.route('/jobs/', methods=['POST'], strict_slashes=False)
@auth_required
def submit_job():
    """Queue a new job from the job XML in the request body.

    A job which does not match the schema is refused with the list of errors,
    unless ignore_validation_errors is set.
    """
    if request.mimetype not in ('application/xml', 'text/xml'):
        raise UnsupportedMediaType415('Request body must be job XML')
    ignore_errors = request.args.get(
        'ignore_validation_errors', type=stringbool, default=False)
    try:
        xmljob = parse_untrusted_xml(request.data)
        errors = [] if ignore_errors else _get_schema_errors(xmljob)
        if not errors:
            job = JobsRPC().process_xmljob(xmljob, identity.current.user)
            session.flush()
    except Exception as e:
        log.exception('Failed to import job')
        raise BadRequest400('Failed to import job because of: %s' % e)
    if errors:
        response = jsonify({'errors': errors})
        response.status_code = 400
        return response
    response = jsonify({'id': job.id, 't_id': job.t_id})
    response.status_code = 201
    response.headers.add('Location', absolute_url('/jobs/%s' % job.id))
    return response


def _definition_response(obj):
    xml = lxml.etree.tostring(
        obj.to_xml(clone=True, include_enclosing_job=True),
        pretty_print=True, encoding='utf8')
    return Response(xml, content_type='application/xml')


@app.route('/jobs/<int:id>/definition', methods=['GET'])
def get_job_definition(id):
    """Return the job XML without results, ready to be submitted as a new job."""
    try:
        job = Job.by_id(id)
    except NoResultFound:
        raise NotFound404('Job not found')
    return _definition_response(job)


@app.route('/recipesets/<int:id>/definition', methods=['GET'])
def get_recipeset_definition(id):
    """Return job XML with only this recipe set, ready to be submitted as a new job."""
    try:
        recipeset = RecipeSet.by_id(id)
    except NoResultFound:
        raise NotFound404('Recipe set not found')
    return _definition_response(recipeset)
