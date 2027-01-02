# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging
from datetime import UTC
from importlib.resources import files

from flask import Response, jsonify, request
from flask.typing import ResponseReturnValue
from lxml import etree

from bkr.common.bexceptions import BX
from bkr.server import identity
from bkr.server.app import app
from bkr.server.bexceptions import BeakerException, DatabaseLookupError
from bkr.server.core.errors import DomainError
from bkr.server.core.users import to_user_response
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    Forbidden403,
    NotFound404,
    UnsupportedMediaType415,
    auth_required,
    convert_internal_errors,
    read_json_request,
    stringbool,
)
from bkr.server.jobs import service
from bkr.server.jobs.schemas import (
    AddCommentRequest,
    CommentResponse,
    CommentsResponse,
    SubmitInventoryJobRequest,
    SubmitInventoryJobResponse,
    UpdateJobRequest,
    UpdateJobResponse,
    UpdateRecipeSetStatusRequest,
)
from bkr.server.jobs.xml import parse_job_xml
from bkr.server.model import (
    Job,
    RecipeSet,
    RecipeSetComment,
    TaskBase,
    TaskPriority,
)
from bkr.server.util import absolute_url, parse_untrusted_xml

log = logging.getLogger(__name__)

_JOB_SCHEMA = etree.parse(files("bkr.common").joinpath("schema/beaker-job.rng").open("rb"))


def _get_schema_errors(xmljob: etree._Element) -> list[dict[str, int | str]]:
    schema = etree.RelaxNG(_JOB_SCHEMA)
    if schema.validate(xmljob):
        return []
    return [
        {"line": error.line, "column": error.column, "message": error.message}
        for error in schema.error_log
    ]


@app.route("/jobs/", methods=["POST"], strict_slashes=False)
@auth_required
def submit_job() -> ResponseReturnValue:
    """Submit a job from the job XML in the request body.

    A job which does not match the schema is refused with the list of errors,
    unless ignore_validation_errors is set.
    """
    if request.mimetype not in ("application/xml", "text/xml"):
        raise UnsupportedMediaType415("Request body must be job XML")
    ignore_errors = request.args.get("ignore_validation_errors", type=stringbool, default=False)
    try:
        xmljob = parse_untrusted_xml(request.data)
        errors = [] if ignore_errors else _get_schema_errors(xmljob)
        if not errors:
            job = service.submit_job(session, parse_job_xml(xmljob), user=identity.current.user)
    except (BX, DatabaseLookupError, DomainError, ValueError, etree.XMLSyntaxError) as e:
        log.exception("Failed to import job")
        raise BadRequest400("Failed to import job because of: %s" % e)
    if errors:
        raise BadRequest400("The job XML does not match the schema", errors=errors)
    return (
        jsonify({"id": job.id, "t_id": job.t_id}),
        201,
        {"Location": absolute_url("/jobs/%s" % job.id)},
    )


@app.route("/jobs/<int:id>", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=UpdateJobResponse, errors=(401, 403, 404, 415)))
def update_job(id: int, json: UpdateJobRequest) -> UpdateJobResponse:
    job = service.update_job(session, id, json, user=identity.current.user)
    return UpdateJobResponse(
        id=job.id,
        whiteboard=job.whiteboard,
        retention_tag=job.retention_tag.tag,
        product=job.product.name if job.product else None,
        cc=list(job.cc),
    )


@app.route("/jobs/<int:id>", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409)))
def delete_job(id: int) -> tuple[str, int]:
    service.delete_job(session, id, user=identity.current.user)
    return "", 204


@app.route("/jobs/+inventory", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=SubmitInventoryJobResponse, errors=(401, 409, 415)))
def submit_inventory_job(json: SubmitInventoryJobRequest) -> SubmitInventoryJobResponse:
    """Submit a job which scans the hardware of a system.

    If dryrun is set, only the job XML is returned and nothing is submitted.
    """
    with convert_internal_errors():
        job = service.submit_inventory_job(session, json, user=identity.current.user)
    return _get_inventory_response(job)


def _get_inventory_response(job: Job) -> SubmitInventoryJobResponse:
    job_xml = etree.tostring(job.to_xml(clone=True), encoding=str)
    if job.id is None:
        return SubmitInventoryJobResponse(job_id=None, recipe_id=None, status=None, job_xml=job_xml)
    recipe = job.recipesets[0].recipes[0]
    return SubmitInventoryJobResponse(
        job_id=job.t_id, recipe_id=recipe.id, status=str(recipe.status), job_xml=job_xml
    )


def _get_recipeset(id: int) -> RecipeSet:
    recipeset = session.get(RecipeSet, id)
    if recipeset is None:
        raise NotFound404("Recipe set %s not found" % id)
    return recipeset


def _definition_response(obj: Job | RecipeSet) -> Response:
    xml = etree.tostring(
        obj.to_xml(clone=True, include_enclosing_job=True), pretty_print=True, encoding="utf8"
    )
    return Response(xml, content_type="application/xml")


@app.route("/jobs/<int:id>/definition", methods=["GET"])
@api.validate(resp=ApiResponse("HTTP_200", errors=(404,), media_type="application/xml"))
def get_job_definition(id: int) -> Response:
    """Return the job XML without results, ready to be submitted as a new job."""
    job = session.get(Job, id)
    if job is None:
        raise NotFound404("Job not found")
    return _definition_response(job)


@app.route("/recipesets/<int:id>/definition", methods=["GET"])
@api.validate(resp=ApiResponse("HTTP_200", errors=(404,), media_type="application/xml"))
def get_recipeset_definition(id: int) -> Response:
    """Return job XML with only this recipe set, ready to be submitted as a new job."""
    return _definition_response(_get_recipeset(id))


@app.route("/recipesets/<int:id>", methods=["GET"])
def get_recipeset(id):
    """
    Provides detailed information about a recipe set in JSON format.

    :param id: ID of the recipe set.
    """
    recipeset = _get_recipeset(id)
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
    recipeset = _get_recipeset(id)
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
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409, 415)))
def update_recipeset_status(id: int, json: UpdateRecipeSetStatusRequest) -> tuple[str, int]:
    """
    Updates the status of a recipe set.

    Currently the only allowed value for status is 'Cancelled', which has the
    effect of cancelling all recipes in the recipe set that have not finished yet.

    :param id: ID of the recipe set.
    :jsonparam string status: The new status. Must be 'Cancelled'.
    :jsonparam string msg: A message describing the reason for updating the status.
    """
    recipeset = _get_recipeset(id)
    if not recipeset.can_cancel(identity.current.user):
        raise Forbidden403("Cannot update recipe set status")
    with convert_internal_errors():
        recipeset.record_activity(
            user=identity.current.user, service="HTTP", field="Status", action="Cancelled"
        )
        recipeset.cancel(msg=json.msg or None)
    return "", 204


def _to_comment_response(comment: RecipeSetComment) -> CommentResponse:
    return CommentResponse(
        id=comment.id,
        user=to_user_response(comment.user),
        comment=comment.comment,
        created=comment.created.replace(tzinfo=UTC),
    )


@app.route("/recipesets/<int:id>/comments/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=CommentsResponse, errors=(404,)))
def get_recipeset_comments(id: int) -> CommentsResponse:
    """
    Returns a JSON collection of comments made on a recipe set.

    :param id: ID of the recipe set.
    """
    recipeset = _get_recipeset(id)
    return CommentsResponse(
        entries=[_to_comment_response(comment) for comment in recipeset.comments]
    )


@app.route("/recipesets/<int:id>/comments/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=CommentResponse, errors=(401, 403, 404, 415)))
def post_recipeset_comment(id: int, json: AddCommentRequest) -> CommentResponse:
    """
    Adds a new comment to a recipe set.

    :param id: ID of the recipe set.
    :jsonparam string comment: Comment text.
    """
    recipeset = _get_recipeset(id)
    if not recipeset.can_comment(identity.current.user):
        raise Forbidden403("Cannot post recipe set comment")
    with convert_internal_errors():
        comment = RecipeSetComment(user=identity.current.user, comment=json.comment)
        recipeset.comments.append(comment)
    session.flush()
    session.refresh(comment)
    return _to_comment_response(comment)
