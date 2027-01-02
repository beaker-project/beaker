# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging
from datetime import UTC
from importlib.resources import files

from flask import Response, jsonify, request
from flask.typing import ResponseReturnValue
from lxml import etree
from pydantic import MISSING

from bkr.common.bexceptions import BX
from bkr.server import identity
from bkr.server.app import app
from bkr.server.bexceptions import BeakerException, DatabaseLookupError
from bkr.server.core.distro_trees import to_distro_tree_name_response
from bkr.server.core.errors import DomainError
from bkr.server.core.installations import to_installation_response
from bkr.server.core.times import to_utc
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
    stringbool,
)
from bkr.server.jobs import service
from bkr.server.jobs.schemas import (
    AddCommentRequest,
    CommentResponse,
    CommentsResponse,
    GuestResourceResponse,
    PossibleSystemResponse,
    RecipeLogResponse,
    RecipeNameResponse,
    RecipePartitionResponse,
    RecipeRepoResponse,
    RecipeSetGuestRecipeResponse,
    RecipeSetMachineRecipeResponse,
    RecipeSetResponse,
    RecipeSystemResponse,
    RecipeTaskDetailsResponse,
    RecipeTaskLibraryResponse,
    RecipeTaskParamResponse,
    RecipeTaskResponse,
    RecipeTaskResultResponse,
    SubmitInventoryJobRequest,
    SubmitInventoryJobResponse,
    SystemResourceResponse,
    UpdateJobRequest,
    UpdateJobResponse,
    UpdateRecipeSetRequest,
    UpdateRecipeSetStatusRequest,
    UpdateReservationResponse,
    VirtResourceResponse,
)
from bkr.server.jobs.xml import parse_job_xml
from bkr.server.model import (
    GuestRecipe,
    Job,
    LogRecipe,
    LogRecipeTask,
    LogRecipeTaskResult,
    MachineRecipe,
    Recipe,
    RecipeReservationRequest,
    RecipeResource,
    RecipeSet,
    RecipeSetComment,
    RecipeTask,
    RecipeTaskResult,
    SystemResource,
    TaskBase,
    TaskPriority,
    User,
    VirtResource,
)
from bkr.server.util import absolute_url, parse_untrusted_xml, url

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


def _to_comment_response(comment: RecipeSetComment) -> CommentResponse:
    return CommentResponse(
        id=comment.id,
        user=to_user_response(comment.user),
        comment=comment.comment,
        created=comment.created.replace(tzinfo=UTC),
    )


def _to_log_response(
    log_file: LogRecipe | LogRecipeTask | LogRecipeTaskResult,
) -> RecipeLogResponse:
    return RecipeLogResponse(
        id=log_file.id,
        path=log_file.combined_path,
        href=url(log_file.href),
        start_time=to_utc(log_file.start_time),
    )


def _to_result_response(result: RecipeTaskResult, user: User | None) -> RecipeTaskResultResponse:
    return RecipeTaskResultResponse(
        id=result.id,
        path=result.path,
        message=result.log,
        result=result.result,
        score=None if result.score is None else float(result.score),
        start_time=to_utc(result.start_time),
        logs=[_to_log_response(log_file) for log_file in result.logs],
        comments=[_to_comment_response(comment) for comment in result.comments],
        can_comment=result.can_comment(user),
    )


def _to_task_response(task: RecipeTask, user: User | None) -> RecipeTaskResponse:
    distro_tree = task.recipe.distro_tree
    return RecipeTaskResponse(
        id=task.id,
        t_id=task.t_id,
        recipe_id=task.recipe_id,
        name=task.name,
        version=task.version,
        role=task.role,
        status=task.status,
        result=task.result,
        is_finished=task.is_finished(),
        start_time=to_utc(task.start_time),
        finish_time=to_utc(task.finish_time),
        fetch_url=task.fetch_url,
        fetch_subdir=task.fetch_subdir,
        params=[
            RecipeTaskParamResponse(id=param.id, name=param.name, value=param.value)
            for param in task.params
        ],
        task=RecipeTaskLibraryResponse(id=task.task.id, name=task.task.name) if task.task else None,
        distro_tree=to_distro_tree_name_response(distro_tree) if distro_tree else None,
        logs=[_to_log_response(log_file) for log_file in task.logs],
        comments=[_to_comment_response(comment) for comment in task.comments],
        can_comment=task.can_comment(user),
    )


def _to_task_details_response(task: RecipeTask, user: User | None) -> RecipeTaskDetailsResponse:
    return RecipeTaskDetailsResponse(
        **dict(_to_task_response(task, user)),
        results=[_to_result_response(result, user) for result in task.results],
    )


def _to_resource_response(
    resource: RecipeResource,
) -> SystemResourceResponse | GuestResourceResponse | VirtResourceResponse:
    if isinstance(resource, SystemResource):
        return SystemResourceResponse(
            type="system",
            fqdn=resource.fqdn,
            system=RecipeSystemResponse(id=resource.system.id, fqdn=resource.system.fqdn),
        )
    if isinstance(resource, VirtResource):
        return VirtResourceResponse(
            type="virt",
            fqdn=resource.fqdn,
            instance_id=str(resource.instance_id),
            floating_ip=str(resource.floating_ip) if resource.floating_ip else None,
            instance_created=to_utc(resource.instance_created),
            instance_deleted=to_utc(resource.instance_deleted),
        )
    return GuestResourceResponse(type="guest", fqdn=resource.fqdn)


def _to_reservation_response(
    reservation: RecipeReservationRequest | None,
) -> UpdateReservationResponse:
    if reservation is None:
        return UpdateReservationResponse.model_validate(RecipeReservationRequest.empty_json())
    return UpdateReservationResponse(
        id=reservation.id,
        recipe_id=reservation.recipe_id,
        reserve=True,
        duration=reservation.duration,
        when=reservation.when,
    )


def _get_recipe_fields(recipe: Recipe, user: User | None) -> dict[str, object]:
    distro_tree, installation = recipe.distro_tree, recipe.installation
    resource, time_remaining = recipe.resource, recipe.time_remaining
    is_waiting = recipe.is_finished() and not recipe.recipeset.is_finished()
    return {
        "id": recipe.id,
        "t_id": recipe.t_id,
        "recipe_id": recipe.id,
        "job_id": recipe.recipeset.job.t_id,
        "position_in_job": recipe.position_in_job,
        "whiteboard": recipe.whiteboard,
        "role": recipe.role,
        "status": recipe.status,
        "result": recipe.result,
        "is_finished": recipe.is_finished(),
        "is_deleted": recipe.is_deleted,
        "reviewed": recipe.get_reviewed_state(user) if user else None,
        "start_time": to_utc(recipe.start_time),
        "finish_time": to_utc(recipe.finish_time),
        "time_remaining_seconds": (
            None if time_remaining is None else int(time_remaining.total_seconds())
        ),
        "distro_tree": to_distro_tree_name_response(distro_tree) if distro_tree else None,
        "resource": _to_resource_response(resource) if resource else None,
        "installation": to_installation_response(installation) if installation else None,
        "logs": [_to_log_response(log_file) for log_file in recipe.logs],
        "packages": [package.package for package in recipe.custom_packages],
        "repos": [RecipeRepoResponse(name=repo.name, url=repo.url) for repo in recipe.repos],
        "partitions": [
            RecipePartitionResponse.model_validate(partition)
            for partition in recipe._parse_partitions()
        ],
        "ks_appends": [ks_append.ks_append for ks_append in recipe.ks_appends],
        "ks_meta": recipe.ks_meta,
        "kernel_options": recipe.kernel_options,
        "kernel_options_post": recipe.kernel_options_post,
        "possible_systems": [PossibleSystemResponse(fqdn=system.fqdn) for system in recipe.systems],
        "reservation_request": _to_reservation_response(recipe.reservation_request),
        "reservation_held_by_recipes": [
            RecipeNameResponse(id=other.id, t_id=other.t_id, whiteboard=other.whiteboard)
            for other in recipe.recipeset.recipes
            if is_waiting and not other.is_finished()
        ],
        "can_edit": user is not None and recipe.can_edit(user),
        "can_comment": recipe.can_comment(user),
        "can_set_reviewed_state": user is not None,
        "can_update_reservation_request": (
            user is not None and recipe.can_update_reservation_request(user)
        ),
        "clone_href": recipe.clone_link(),
        "ntasks": recipe.ntasks,
        "ptasks": recipe.ptasks,
        "wtasks": recipe.wtasks,
        "ftasks": recipe.ftasks,
        "ktasks": recipe.ktasks,
        "ttasks": recipe.ttasks,
    }


def _to_guest_recipe_response(
    recipe: GuestRecipe, user: User | None
) -> RecipeSetGuestRecipeResponse:
    return RecipeSetGuestRecipeResponse.model_validate(
        {
            **_get_recipe_fields(recipe, user),
            "guestname": recipe.guestname,
            "guestargs": recipe.guestargs,
            "tasks": [_to_task_details_response(task, user) for task in recipe.tasks],
        }
    )


def _to_machine_recipe_response(
    recipe: MachineRecipe, user: User | None
) -> RecipeSetMachineRecipeResponse:
    return RecipeSetMachineRecipeResponse.model_validate(
        {
            **_get_recipe_fields(recipe, user),
            "guest_recipes": [_to_guest_recipe_response(guest, user) for guest in recipe.guests],
            "tasks": [_to_task_response(task, user) for task in recipe.tasks],
        }
    )


def _to_recipeset_response(recipeset: RecipeSet, user: User | None) -> RecipeSetResponse:
    return RecipeSetResponse(
        id=recipeset.id,
        t_id=recipeset.t_id,
        status=recipeset.status,
        priority=recipeset.priority,
        waived=recipeset.waived,
        queue_time=recipeset.queue_time.replace(tzinfo=UTC),
        is_finished=recipeset.is_finished(),
        can_cancel=user is not None and recipeset.can_cancel(user),
        can_change_priority=user is not None and recipeset.can_change_priority(user),
        can_comment=recipeset.can_comment(user),
        can_waive=user is not None and recipeset.can_waive(user),
        allowed_priorities=recipeset.allowed_priorities(user),
        possible_priorities=list(TaskPriority),
        comments=[_to_comment_response(comment) for comment in recipeset.comments],
        clone_href=recipeset.clone_link(),
        ntasks=recipeset.ntasks,
        ptasks=recipeset.ptasks,
        wtasks=recipeset.wtasks,
        ftasks=recipeset.ftasks,
        ktasks=recipeset.ktasks,
        ttasks=recipeset.ttasks,
        machine_recipes=[
            _to_machine_recipe_response(recipe, user) for recipe in recipeset.machine_recipes
        ],
    )


@app.route("/recipesets/<int:id>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=RecipeSetResponse, errors=(404,)))
def get_recipeset(id: int) -> RecipeSetResponse:
    """
    Provides detailed information about a recipe set in JSON format.

    :param id: ID of the recipe set.
    """
    return _to_recipeset_response(_get_recipeset(id), identity.current.user)


def _update_recipeset(recipeset: RecipeSet, changes: UpdateRecipeSetRequest) -> None:
    user = identity.current.user

    def record_activity(field: str, old: str, new: str) -> None:
        recipeset.record_activity(
            user=user, service="HTTP", action="Changed", field=field, old=old, new=new
        )

    priority, waived = changes.priority, changes.waived
    if priority is not MISSING and priority != recipeset.priority:
        if not recipeset.can_change_priority(user):
            raise Forbidden403("Cannot change recipe set %s priority" % recipeset.id)
        allowed = recipeset.allowed_priorities(user)
        if priority not in allowed:
            raise Forbidden403(
                "Cannot set recipe set %s priority to %s, permitted priorities are: %s"
                % (recipeset.id, priority, " ".join(str(pri) for pri in allowed))
            )
        record_activity("Priority", old=recipeset.priority.value, new=priority.value)
        recipeset.priority = priority
    if waived is not MISSING and waived != recipeset.waived:
        if not recipeset.can_waive(user):
            raise Forbidden403("Cannot waive recipe set %s" % recipeset.id)
        record_activity("Waived", old=str(recipeset.waived), new=str(waived))
        recipeset.waived = waived


@app.route("/recipesets/<int:id>", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=RecipeSetResponse, errors=(401, 403, 404, 415)))
def update_recipeset(id: int, json: UpdateRecipeSetRequest) -> RecipeSetResponse:
    """
    Updates the attributes of a recipe set.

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
    _update_recipeset(recipeset, json)
    return _to_recipeset_response(recipeset, identity.current.user)


@app.route("/recipesets/by-taskspec/<taskspec>", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 415)))
def update_recipeset_by_taskspec(taskspec: str, json: UpdateRecipeSetRequest) -> tuple[str, int]:
    """
    Updates the attributes of a recipe set identified by a taskspec. The valid type
    of a taskspec is either J(job) or RS(recipe-set). If a taskspec format is
    J:<id>, all the recipe sets in this job will be updated.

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
    if isinstance(obj, Job):
        for recipeset in obj.recipesets:
            _update_recipeset(recipeset, json)
    elif isinstance(obj, RecipeSet):
        _update_recipeset(obj, json)
    return "", 204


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
