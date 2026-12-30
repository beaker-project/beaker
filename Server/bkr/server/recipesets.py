# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging

from flask import jsonify, request
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.app import app
from bkr.server.bexceptions import BeakerException
from bkr.server.flask_util import (
    BadRequest400,
    Forbidden403,
    NotFound404,
    auth_required,
    convert_internal_errors,
    read_json_request,
)
from bkr.server.model import (
    Job,
    RecipeSet,
    RecipeSetComment,
    TaskBase,
    TaskPriority,
    TaskStatus,
    session,
)

log = logging.getLogger(__name__)


def _get_rs_by_id(id):
    try:
        return RecipeSet.by_id(id)
    except NoResultFound:
        raise NotFound404("Recipe set %s not found" % id)


@app.route("/recipesets/<int:id>", methods=["GET"])
def get_recipeset(id):
    """
    Provides detailed information about a recipe set in JSON format.

    :param id: ID of the recipe set.
    """
    recipeset = _get_rs_by_id(id)
    return jsonify(recipeset.__json__())


def _update_recipeset(recipeset, data=None):
    if not data:
        data = {}

    def record_activity(field, old=None, new=None, action="Changed"):
        recipeset.record_activity(
            user=identity.current.user, service="HTTP", action=action, field=field, old=old, new=new
        )

    with convert_internal_errors():
        if "priority" in data:
            priority = TaskPriority.from_string(data["priority"])
            if priority != recipeset.priority:
                if not recipeset.can_change_priority(identity.current.user):
                    raise Forbidden403("Cannot change recipe set %s priority" % recipeset.id)
                allowed = recipeset.allowed_priorities(identity.current.user)
                if priority not in allowed:
                    raise Forbidden403(
                        "Cannot set recipe set %s priority to %s, "
                        "permitted priorities are: %s"
                        % (recipeset.id, priority, " ".join(str(pri) for pri in allowed))
                    )
                record_activity("Priority", old=recipeset.priority.value, new=priority.value)
                recipeset.priority = priority
        if "waived" in data:
            if not isinstance(data["waived"], bool):
                raise ValueError("waived key must be true or false")
            waived = data["waived"]
            if waived != recipeset.waived:
                if not recipeset.can_waive(identity.current.user):
                    raise Forbidden403("Cannot waive recipe set %s" % recipeset.id)
                record_activity("Waived", old=str(recipeset.waived), new=str(waived))
                recipeset.waived = waived


@app.route("/recipesets/<int:id>", methods=["PATCH"])
@auth_required
def update_recipeset(id):
    """
    Updates the attributes of a recipe set. The request must be
    :mimetype:`application/json`.

    :param id: ID of the recipe set.
    :jsonparam string priority: Priority for the recipe set. Must be one of
      'Low', 'Medium', 'Normal', 'High', or 'Urgent'. This can only be changed
      while a recipe set is still queued. Job owners can generally only
      *decrease* the priority of their recipe set, queue admins can increase
      it.
    :jsonparam boolean waived: If true, the recipe set will be waived, regardless
      of its result.
    """
    recipeset = _get_rs_by_id(id)
    data = read_json_request(request)
    _update_recipeset(recipeset, data)
    return jsonify(recipeset.__json__())


@app.route("/recipesets/by-taskspec/<taskspec>", methods=["PATCH"])
@auth_required
def update_recipeset_by_taskspec(taskspec):
    """
    Updates the attributes of a recipe set identified by a taskspec. The valid type
    of a taskspec is either J(job) or RS(recipe-set). If a taskspec format is
    J:<id>, all the recipe sets in this job will be updated. The request must be
    :mimetype:`application/json`.

    :param taskspec: A taskspec argument that identifies a job or recipe set.
    :jsonparam string priority: Priority for the recipe set. Must be one of
      'Low', 'Medium', 'Normal', 'High', or 'Urgent'. This can only be changed
      while a recipe set is still queued. Job owners can generally only
      *decrease* the priority of their recipe set, queue admins can increase
      it.
    :jsonparam boolean waived: If true, the recipe set will be waived, regardless
      of its result.
    """
    if not taskspec.startswith(("J", "RS")):
        raise BadRequest400("Taskspec type must be one of [J, RS]")
    try:
        obj = TaskBase.get_by_t_id(taskspec)
    except BeakerException as exc:
        raise NotFound404(str(exc))
    data = read_json_request(request)
    if isinstance(obj, Job):
        for rs in obj.recipesets:
            _update_recipeset(rs, data)
    elif isinstance(obj, RecipeSet):
        _update_recipeset(obj, data)
    return jsonify(obj.__json__())


@app.route("/recipesets/<int:id>/status", methods=["POST"])
@auth_required
def update_recipeset_status(id):
    """
    Updates the status of a recipe set. The request must be :mimetype:`application/json`.

    Currently the only allowed value for status is 'Cancelled', which has the
    effect of cancelling all recipes in the recipe set that have not finished yet.

    :param id: ID of the recipe set.
    :jsonparam string status: The new status. Must be 'Cancelled'.
    :jsonparam string msg: A message describing the reason for updating the status.
    """
    recipeset = _get_rs_by_id(id)
    if not recipeset.can_cancel(identity.current.user):
        raise Forbidden403("Cannot update recipe set status")
    data = read_json_request(request)
    if "status" not in data:
        raise BadRequest400("Missing status")
    status = TaskStatus.from_string(data["status"])
    msg = data.get("msg", None) or None
    if status != TaskStatus.cancelled:
        raise BadRequest400('Status must be "Cancelled"')
    with convert_internal_errors():
        recipeset.record_activity(
            user=identity.current.user, service="HTTP", field="Status", action="Cancelled"
        )
        recipeset.cancel(msg=msg)
    return "", 204


@app.route("/recipesets/<int:id>/comments/", methods=["GET"])
def get_recipeset_comments(id):
    """
    Returns a JSON collection of comments made on a recipe set.

    :param id: ID of the recipe set.
    """
    recipeset = _get_rs_by_id(id)
    with convert_internal_errors():
        return jsonify({"entries": recipeset.comments})


@app.route("/recipesets/<int:id>/comments/", methods=["POST"])
@auth_required
def post_recipeset_comment(id):
    """
    Adds a new comment to a recipe set. The request must be :mimetype:`application/json`.

    :param id: ID of the recipe set.
    :jsonparam string comment: Comment text.
    """
    recipeset = _get_rs_by_id(id)
    if not recipeset.can_comment(identity.current.user):
        raise Forbidden403("Cannot post recipe set comment")
    data = read_json_request(request)
    if "comment" not in data:
        raise BadRequest400('Missing "comment" key')
    with convert_internal_errors():
        comment = RecipeSetComment(user=identity.current.user, comment=data["comment"])
        recipeset.comments.append(comment)
    session.flush()  # to populate the id
    return jsonify(comment.__json__())
