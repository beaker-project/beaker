# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging
from datetime import UTC
from importlib.resources import files

from flask import Response, jsonify, redirect, request
from flask.typing import ResponseReturnValue
from lxml import etree
from pydantic import MISSING
from werkzeug.wrappers import Response as BaseResponse

from bkr.common.bexceptions import BX
from bkr.server import identity
from bkr.server.app import app
from bkr.server.bexceptions import BeakerException, DatabaseLookupError
from bkr.server.core.distro_trees import to_distro_tree_name_response
from bkr.server.core.errors import DomainError
from bkr.server.core.installations import to_installation_response
from bkr.server.core.schemas import LogResponse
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
    ExtendWatchdogRequest,
    ExtendWatchdogResponse,
    GuestRecipeResponse,
    GuestResourceResponse,
    JobFieldsResponse,
    JobGroupResponse,
    JobProductResponse,
    JobRetentionTagResponse,
    MachineRecipeResponse,
    PossibleSystemResponse,
    RecipeFieldsResponse,
    RecipeLogResponse,
    RecipeNameResponse,
    RecipePartitionResponse,
    RecipeRecipeSetResponse,
    RecipeRepoResponse,
    RecipeResponse,
    RecipeSetGuestRecipeResponse,
    RecipeSetMachineRecipeResponse,
    RecipeSetResponse,
    RecipeSystemResponse,
    RecipeTaskDetailsResponse,
    RecipeTaskLibraryResponse,
    RecipeTaskParamResponse,
    RecipeTaskResponse,
    RecipeTaskResultResponse,
    ResultsXmlQuery,
    SubmitInventoryJobRequest,
    SubmitInventoryJobResponse,
    SystemResourceResponse,
    TaskResultsResponse,
    TaskResultSummaryResponse,
    UpdateJobRequest,
    UpdateJobResponse,
    UpdateRecipeRequest,
    UpdateRecipeSetRequest,
    UpdateRecipeSetStatusRequest,
    UpdateReservationRequest,
    UpdateReservationResponse,
    VirtResourceResponse,
)
from bkr.server.jobs.xml import parse_job_xml
from bkr.server.junitxml import recipe_to_junit_xml
from bkr.server.model import (
    Group,
    GroupMembershipType,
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
    RecipeTaskComment,
    RecipeTaskResult,
    RecipeTaskResultComment,
    ReservationDuration,
    SystemResource,
    TaskBase,
    TaskPriority,
    TaskStatus,
    User,
    VirtResource,
)
from bkr.server.products.repository import ProductRepository
from bkr.server.retention_tags.repository import RetentionTagRepository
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


def _to_comment_response(
    comment: RecipeSetComment | RecipeTaskComment | RecipeTaskResultComment,
) -> CommentResponse:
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
    values = reservation or RecipeReservationRequest(ReservationDuration())
    return UpdateReservationResponse(
        id=values.id,
        recipe_id=values.recipe_id,
        reserve=reservation is not None,
        duration=values.duration,
        when=values.when,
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


def _get_recipeset_fields(recipeset: RecipeSet, user: User | None) -> dict[str, object]:
    return {
        "id": recipeset.id,
        "t_id": recipeset.t_id,
        "status": recipeset.status,
        "priority": recipeset.priority,
        "waived": recipeset.waived,
        "queue_time": recipeset.queue_time.replace(tzinfo=UTC),
        "is_finished": recipeset.is_finished(),
        "can_cancel": user is not None and recipeset.can_cancel(user),
        "can_change_priority": user is not None and recipeset.can_change_priority(user),
        "can_comment": recipeset.can_comment(user),
        "can_waive": user is not None and recipeset.can_waive(user),
        "allowed_priorities": recipeset.allowed_priorities(user),
        "possible_priorities": list(TaskPriority),
        "comments": [_to_comment_response(comment) for comment in recipeset.comments],
        "clone_href": recipeset.clone_link(),
        "ntasks": recipeset.ntasks,
        "ptasks": recipeset.ptasks,
        "wtasks": recipeset.wtasks,
        "ftasks": recipeset.ftasks,
        "ktasks": recipeset.ktasks,
        "ttasks": recipeset.ttasks,
    }


def _to_recipeset_response(recipeset: RecipeSet, user: User | None) -> RecipeSetResponse:
    return RecipeSetResponse.model_validate(
        {
            **_get_recipeset_fields(recipeset, user),
            "machine_recipes": [
                _to_machine_recipe_response(recipe, user) for recipe in recipeset.machine_recipes
            ],
        }
    )


def _to_group_response(group: Group) -> JobGroupResponse:
    return JobGroupResponse(
        id=group.group_id,
        group_name=group.group_name,
        display_name=group.display_name,
        description=group.description,
        membership_type=group.membership_type,
        ldap=group.membership_type == GroupMembershipType.ldap,
    )


def _to_job_response(job: Job, user: User | None) -> JobFieldsResponse:
    can_change_retention_tag = user is not None and job.can_change_retention_tag(user)
    can_change_product = user is not None and job.can_change_product(user)
    retention_tags = RetentionTagRepository(session).list_all() if can_change_retention_tag else []
    products = ProductRepository(session).list_all() if can_change_product else []
    return JobFieldsResponse(
        id=job.id,
        t_id=job.t_id,
        submitter=to_user_response(job.submitter or job.owner),
        owner=to_user_response(job.owner),
        group=_to_group_response(job.group) if job.group else None,
        status=job.status,
        result=job.result,
        is_finished=job.is_finished(),
        is_deleted=job.is_deleted,
        whiteboard=job.whiteboard,
        cc=[cc.email_address for cc in job._job_ccs],
        submitted_time=job.recipesets[0].queue_time.replace(tzinfo=UTC),
        retention_tag=job.retention_tag.tag,
        product=job.product.name if job.product else None,
        recipe_count=job.recipe_count,
        possible_retention_tags=(
            [
                JobRetentionTagResponse(tag=tag.tag, needs_product=tag.needs_product)
                for tag in retention_tags
            ]
            if can_change_retention_tag
            else MISSING
        ),
        possible_products=(
            [JobProductResponse(name=product.name) for product in products]
            if can_change_product
            else MISSING
        ),
        can_cancel=user is not None and job.can_cancel(user),
        can_change_product=can_change_product,
        can_change_retention_tag=can_change_retention_tag,
        can_delete=user is not None and job.can_delete(user),
        can_edit=user is not None and job.can_edit(user),
        clone_href=job.clone_link(),
        ntasks=job.ntasks,
        ptasks=job.ptasks,
        wtasks=job.wtasks,
        ftasks=job.ftasks,
        ktasks=job.ktasks,
        ttasks=job.ttasks,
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


def _get_recipe(id: int) -> Recipe:
    recipe = session.get(Recipe, id)
    if recipe is None:
        raise NotFound404("Recipe not found")
    return recipe


def _record_recipe_activity(recipe: Recipe, field: str, old: object, new: object) -> None:
    recipe.record_activity(
        user=identity.current.user, service="HTTP", action="Changed", field=field, old=old, new=new
    )


def to_recipe_response(recipe: Recipe, user: User | None) -> RecipeResponse:
    """Return the recipe with its tasks, recipe set and job as a response body."""
    recipeset = RecipeRecipeSetResponse.model_validate(
        {
            **_get_recipeset_fields(recipe.recipeset, user),
            "job": _to_job_response(recipe.recipeset.job, user),
        }
    )
    fields = {
        **_get_recipe_fields(recipe, user),
        "tasks": [_to_task_details_response(task, user) for task in recipe.tasks],
        "recipeset": recipeset,
    }
    if isinstance(recipe, GuestRecipe):
        host = RecipeFieldsResponse.model_validate(_get_recipe_fields(recipe.hostrecipe, user))
        return RecipeResponse(
            GuestRecipeResponse.model_validate(
                {
                    **fields,
                    "guestname": recipe.guestname,
                    "guestargs": recipe.guestargs,
                    "hostrecipe": host,
                }
            )
        )
    guests = recipe.guests if isinstance(recipe, MachineRecipe) else []
    return RecipeResponse(
        MachineRecipeResponse.model_validate(
            {
                **fields,
                "guest_recipes": [_to_guest_recipe_response(guest, user) for guest in guests],
            }
        )
    )


def mark_reviewed(recipe: Recipe) -> None:
    """Record that the user has seen the recipe, if it does not change any more."""
    user = identity.current.user
    if user and (recipe.is_finished() or recipe.status == TaskStatus.reserved):
        recipe.set_reviewed_state(user, True)


@app.route("/recipes/<int:id>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=RecipeResponse, errors=(404,)))
def get_recipe(id: int) -> RecipeResponse:
    """
    Provides detailed information about a recipe in JSON format.

    :param id: Recipe's id.
    """
    recipe = _get_recipe(id)
    mark_reviewed(recipe)
    return to_recipe_response(recipe, identity.current.user)


@app.route("/recipes/<int:id>", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=RecipeResponse, errors=(401, 403, 404, 415)))
def update_recipe(id: int, json: UpdateRecipeRequest) -> RecipeResponse:
    """
    Updates the attributes of a recipe.

    :param id: Recipe's id.
    :jsonparam string whiteboard: Whiteboard of the recipe.
    :jsonparam boolean reviewed: Whether the user has reviewed the recipe.
    """
    recipe = _get_recipe(id)
    user = identity.current.user
    if not recipe.can_edit(user):
        raise Forbidden403("Cannot edit recipe %s" % recipe.id)
    if json.whiteboard is not MISSING and json.whiteboard != recipe.whiteboard:
        _record_recipe_activity(recipe, "Whiteboard", recipe.whiteboard, json.whiteboard)
        recipe.whiteboard = json.whiteboard
    if json.reviewed is not MISSING:
        recipe.set_reviewed_state(user, json.reviewed)
    return to_recipe_response(recipe, user)


@app.route("/recipes/<int:id>.xml", methods=["GET"])
@api.validate(resp=ApiResponse("HTTP_200", errors=(404,), media_type="text/xml"))
def recipe_xml(id: int, query: ResultsXmlQuery) -> Response:
    """Returns the recipe in Beaker results XML format."""
    recipe = _get_recipe(id)
    xml = etree.tostring(
        recipe.to_xml(clone=False, include_logs=query.include_logs),
        pretty_print=True,
        encoding="utf8",
    )
    return Response(xml, content_type="text/xml; charset=utf-8")


@app.route("/recipes/<int:id>.junit.xml", methods=["GET"])
@api.validate(resp=ApiResponse("HTTP_200", errors=(404,), media_type="text/xml"))
def recipe_junit_xml(id: int) -> Response:
    """
    Returns the recipe in JUnit-compatible XML format.
    """
    xml = recipe_to_junit_xml(_get_recipe(id))
    return Response(xml, content_type="text/xml; charset=utf-8")


@app.route("/recipes/<int:id>/logs/<path:path>", methods=["GET"])
@api.validate(resp=ApiResponse("HTTP_307", errors=(404,)))
def get_recipe_log(id: int, path: str) -> BaseResponse:
    """
    Redirects to the actual storage location for the requested recipe log.

    :param id: Recipe's id.
    :param path: Log path.
    """
    recipe = _get_recipe(id)
    for log in recipe.logs:
        if log.combined_path == path:
            return redirect(log.absolute_url, code=307)
    raise NotFound404("Recipe log %s for recipe %s not found" % (path, id))


@app.route("/recipes/<int:id>/reservation-request", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=UpdateReservationResponse, errors=(401, 403, 404, 415)))
def update_reservation_request(
    id: int, json: UpdateReservationRequest
) -> UpdateReservationResponse:
    """Change whether the system is reserved at the end of the recipe.

    The duration is in seconds, null is the default. The system is reserved when the
    recipe is Aborted (onabort), also when the result is Fail (onfail), also when it is
    Warn (onwarn), or after every result (always).
    """
    recipe = _get_recipe(id)
    if not recipe.can_update_reservation_request(identity.current.user):
        raise Forbidden403("Cannot update the reservation request of recipe %s" % recipe.id)
    with convert_internal_errors():
        if json.reserve:
            existing = recipe.reservation_request
            old_duration = existing.duration if existing else None
            old_condition = existing.when if existing else None
            if not existing:
                recipe.reservation_request = RecipeReservationRequest(ReservationDuration())
            if json.duration is not MISSING:
                duration = ReservationDuration.from_seconds(json.duration)
                recipe.reservation_request.set_duration(duration)
                _record_recipe_activity(
                    recipe, "Reservation Request", old_duration, duration.seconds
                )
            if json.when is not MISSING:
                recipe.reservation_request.set_when(json.when)
                _record_recipe_activity(recipe, "Reservation Condition", old_condition, json.when)
            session.flush()  # to ensure the id is populated
            return _to_reservation_response(recipe.reservation_request)
        if recipe.reservation_request:
            _record_recipe_activity(
                recipe, "Reservation Request", recipe.reservation_request.duration, None
            )
            recipe.reservation_request = None
        return _to_reservation_response(None)


def _extend_watchdog(recipe: Recipe, request: ExtendWatchdogRequest) -> ExtendWatchdogResponse:
    with convert_internal_errors():
        seconds = recipe.extend(request.kill_time)
    return ExtendWatchdogResponse(seconds=seconds)


@app.route("/recipes/<int:recipe_id>/watchdog", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=ExtendWatchdogResponse, errors=(401, 404, 415)))
def extend_watchdog(recipe_id: int, json: ExtendWatchdogRequest) -> ExtendWatchdogResponse:
    """
    Extend the watchdog for a recipe.

    :param recipe_id: The id of the recipe.
    :jsonparam integer kill_time: Time in seconds to extend the watchdog by.
    """
    return _extend_watchdog(_get_recipe(recipe_id), json)


@app.route("/recipes/by-taskspec/<taskspec>/watchdog", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=ExtendWatchdogResponse, errors=(401, 404, 415)))
def extend_watchdog_by_taskspec(
    taskspec: str, json: ExtendWatchdogRequest
) -> ExtendWatchdogResponse:
    """
    Extend the watchdog for a recipe identified by a taskspec. The valid type
    of a taskspec is either R(recipe) or T(recipe-task).
    See :ref:`Specifying tasks <taskspec>` in :manpage:`bkr(1)`.

    :param taskspec: A taskspec argument that identifies a recipe or recipe task.
    :jsonparam integer kill_time: Time in seconds to extend the watchdog by.
    """
    if not taskspec.startswith(("R", "T")):
        raise BadRequest400("Taskspec type must be one of [R, T]")

    try:
        obj = TaskBase.get_by_t_id(taskspec)
    except BeakerException as exc:
        raise NotFound404(str(exc))

    recipe = obj if isinstance(obj, Recipe) else obj.recipe
    return _extend_watchdog(recipe, json)


@app.route("/recipes/by-fqdn/<fqdn>/watchdog", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=ExtendWatchdogResponse, errors=(401, 404, 415)))
def extend_watchdog_by_fqdn(fqdn: str, json: ExtendWatchdogRequest) -> ExtendWatchdogResponse:
    """
    Extend the watchdog for a recipe that is running on the system.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam integer kill_time: Time in seconds to extend the watchdog by.
    """
    recipe = (
        Recipe.query.join(Recipe.watchdog)
        .join(Recipe.resource)
        .filter(RecipeResource.fqdn == fqdn)
        .filter(Recipe.status == TaskStatus.running)
        .one_or_none()
    )
    if recipe is None:
        raise NotFound404("Cannot find any recipe running on %s" % fqdn)
    return _extend_watchdog(recipe, json)


def _get_recipe_task(recipeid: str, taskid: str) -> RecipeTask:
    task = session.get(RecipeTask, int(taskid)) if taskid.isdecimal() else None
    if task is None:
        raise NotFound404("Recipe task not found")
    if recipeid != "_" and str(task.recipe.id) != recipeid:
        raise NotFound404("Recipe task not found")
    return task


@app.route("/recipes/<recipeid>/tasks/<taskid>/logs/<path:path>", methods=["GET"])
@api.validate(resp=ApiResponse("HTTP_307", errors=(404,)))
def get_recipe_task_log(recipeid: str, taskid: str, path: str) -> BaseResponse:
    """
    Redirects to the actual storage location for the requested task log.

    :param recipeid: Recipe id.
    :param taskid: Recipe task id.
    :param path: Log path.
    """
    task = _get_recipe_task(recipeid, taskid)
    for log in task.logs:
        if log.combined_path == path:
            return redirect(log.absolute_url, code=307)
    # If the caller requested TESTOUT.log but only taskout.log exists, give them that instead.
    if path == "TESTOUT.log":
        for log in task.logs:
            if log.combined_path == "taskout.log":
                return redirect(log.absolute_url, code=307)
    raise NotFound404("Task log %s for recipe %s task %s not found" % (path, recipeid, taskid))


@app.route("/recipes/<recipeid>/tasks/<taskid>/comments/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=CommentsResponse, errors=(404,)))
def get_recipe_task_comments(recipeid: str, taskid: str) -> CommentsResponse:
    """
    Returns a JSON collection of comments made on a recipe task.

    :param recipeid: Recipe id.
    :param taskid: Recipe task id.
    """
    task = _get_recipe_task(recipeid, taskid)
    return CommentsResponse(entries=[_to_comment_response(comment) for comment in task.comments])


@app.route("/recipes/<recipeid>/tasks/<taskid>/comments/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=CommentResponse, errors=(401, 403, 404, 415)))
def post_recipe_task_comment(
    recipeid: str, taskid: str, json: AddCommentRequest
) -> CommentResponse:
    """
    Adds a new comment to a recipe task.

    :param recipeid: Recipe id.
    :param taskid: Recipe task id.
    :jsonparam string comment: Comment text.
    """
    task = _get_recipe_task(recipeid, taskid)
    if not task.can_comment(identity.current.user):
        raise Forbidden403("Cannot post recipe task comment")
    with convert_internal_errors():
        comment = RecipeTaskComment(user=identity.current.user, comment=json.comment)
        task.comments.append(comment)
    session.flush()
    session.refresh(comment)
    return _to_comment_response(comment)


def _to_result_summary_response(result: RecipeTaskResult) -> TaskResultSummaryResponse:
    return TaskResultSummaryResponse(
        id=result.id,
        label=result.display_label,
        result=result.result,
        score=None if result.score is None else int(result.score),
        started_at=to_utc(result.start_time),
        logs=[
            LogResponse(id=log_file.id, path=log_file.combined_path, href=url(log_file.href))
            for log_file in result.logs
        ],
    )


@app.route("/recipes/<recipeid>/tasks/<taskid>/results/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=TaskResultsResponse, errors=(404,)))
def get_recipe_task_results(recipeid: str, taskid: str) -> TaskResultsResponse:
    """
    Returns a JSON collection of the results of a recipe task, oldest first.

    :param recipeid: Recipe id.
    :param taskid: Recipe task id.
    """
    task = _get_recipe_task(recipeid, taskid)
    results = sorted(task.results, key=lambda result: result.id)
    return TaskResultsResponse(entries=[_to_result_summary_response(result) for result in results])


def _get_recipe_task_result(recipeid: str, taskid: str, resultid: str) -> RecipeTaskResult:
    result = session.get(RecipeTaskResult, int(resultid)) if resultid.isdecimal() else None
    if result is None:
        raise NotFound404("Recipe task result not found")
    if recipeid != "_" and str(result.recipetask.recipe.id) != recipeid:
        raise NotFound404("Recipe task result not found")
    if taskid != "_" and str(result.recipetask.id) != taskid:
        raise NotFound404("Recipe task result not found")
    return result


@app.route(
    "/recipes/<recipeid>/tasks/<taskid>/results/<resultid>/logs/<path:path>", methods=["GET"]
)
@api.validate(resp=ApiResponse("HTTP_307", errors=(404,)))
def get_recipe_task_result_log(
    recipeid: str, taskid: str, resultid: str, path: str
) -> BaseResponse:
    """
    Redirects to the actual storage location for the requested result log.

    :param recipeid: Recipe id.
    :param taskid: Recipe task id.
    :param resultid: Recipe task result id.
    :param path: Log path.
    """
    result = _get_recipe_task_result(recipeid, taskid, resultid)
    for log in result.logs:
        if log.combined_path == path:
            return redirect(log.absolute_url, code=307)
    raise NotFound404(
        "Result log %s for recipe %s task %s result %s not found"
        % (path, recipeid, taskid, resultid)
    )


@app.route("/recipes/<recipeid>/tasks/<taskid>/results/<resultid>/comments/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=CommentsResponse, errors=(404,)))
def get_recipe_task_result_comments(recipeid: str, taskid: str, resultid: str) -> CommentsResponse:
    """
    Returns a JSON collection of comments made on a recipe task result.

    :param recipeid: Recipe id.
    :param taskid: Recipe task id.
    :param resultid: Recipe task result id.
    """
    result = _get_recipe_task_result(recipeid, taskid, resultid)
    return CommentsResponse(entries=[_to_comment_response(comment) for comment in result.comments])


@app.route("/recipes/<recipeid>/tasks/<taskid>/results/<resultid>/comments/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=CommentResponse, errors=(401, 403, 404, 415)))
def post_recipe_task_result_comment(
    recipeid: str, taskid: str, resultid: str, json: AddCommentRequest
) -> CommentResponse:
    """
    Adds a new comment to a recipe task result.

    :param recipeid: Recipe id.
    :param taskid: Recipe task id.
    :param resultid: Recipe task result id.
    :jsonparam string comment: Comment text.
    """
    result = _get_recipe_task_result(recipeid, taskid, resultid)
    if not result.can_comment(identity.current.user):
        raise Forbidden403("Cannot post recipe task result comment")
    with convert_internal_errors():
        comment = RecipeTaskResultComment(user=identity.current.user, comment=json.comment)
        result.comments.append(comment)
    session.flush()
    session.refresh(comment)
    return _to_comment_response(comment)
