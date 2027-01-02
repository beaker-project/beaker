# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import UTC

from bkr.server.activities.repository import ActivityRepository
from bkr.server.activities.schemas import (
    ActivityJobResponse,
    ActivityLabControllerResponse,
    ActivityListQuery,
    ActivityListResponse,
    ActivityPoolResponse,
    ActivityRecipeResponse,
    ActivityRecipeSetResponse,
    ActivityRecipeSetWithJobResponse,
    ActivityResponse,
    ActivitySystemResponse,
    DistroActivityListQuery,
    DistroActivityListResponse,
    DistroActivityResponse,
    DistroTreeActivityListQuery,
    DistroTreeActivityListResponse,
    DistroTreeActivityResponse,
    GroupActivityListQuery,
    GroupActivityListResponse,
    GroupActivityResponse,
    JobActivityResponse,
    LabControllerActivityListQuery,
    LabControllerActivityListResponse,
    LabControllerActivityResponse,
    OneSystemActivityListQuery,
    OtherActivityResponse,
    PoolActivityListQuery,
    PoolActivityListResponse,
    PoolActivityResponse,
    RecipeActivityResponse,
    RecipeSetActivityResponse,
    SystemActivityListQuery,
    SystemActivityListResponse,
    SystemActivityResponse,
    UserActivityResponse,
)
from bkr.server.api.systems import get_system_by_fqdn
from bkr.server.app import app
from bkr.server.core.distro_trees import (
    to_distro_name_response,
    to_distro_tree_name_response,
)
from bkr.server.core.groups import to_group_summary_response
from bkr.server.core.users import to_user_response
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.model import (
    Activity,
    DistroActivity,
    DistroTreeActivity,
    GroupActivity,
    Job,
    JobActivity,
    LabControllerActivity,
    RecipeActivity,
    RecipeSetActivity,
    SystemActivity,
    SystemPoolActivity,
    UserActivity,
)


def _get_common_fields(activity: Activity) -> dict[str, object]:
    return {
        "id": activity.id,
        "type": activity.type,
        "created": activity.created.replace(tzinfo=UTC),
        "user": activity.user and to_user_response(activity.user),
        "service": activity.service,
        "action": activity.action,
        "field_name": activity.field_name,
        "old_value": activity.old_value,
        "new_value": activity.new_value,
    }


def _to_job(job: Job) -> ActivityJobResponse:
    return ActivityJobResponse(id=job.id, t_id=job.t_id)


def _to_distro_activity(activity: DistroActivity) -> DistroActivityResponse:
    return DistroActivityResponse.model_validate(
        {**_get_common_fields(activity), "distro": to_distro_name_response(activity.object)}
    )


def _to_distro_tree_activity(activity: DistroTreeActivity) -> DistroTreeActivityResponse:
    return DistroTreeActivityResponse.model_validate(
        {
            **_get_common_fields(activity),
            "distro_tree": to_distro_tree_name_response(activity.object),
        }
    )


def _to_group_activity(activity: GroupActivity) -> GroupActivityResponse:
    return GroupActivityResponse.model_validate(
        {**_get_common_fields(activity), "group": to_group_summary_response(activity.object)}
    )


def _to_lab_controller_activity(activity: LabControllerActivity) -> LabControllerActivityResponse:
    return LabControllerActivityResponse.model_validate(
        {
            **_get_common_fields(activity),
            "lab_controller": ActivityLabControllerResponse(fqdn=activity.object.fqdn),
        }
    )


def _to_system_activity(activity: SystemActivity) -> SystemActivityResponse:
    return SystemActivityResponse.model_validate(
        {
            **_get_common_fields(activity),
            "system": ActivitySystemResponse(fqdn=activity.object.fqdn),
        }
    )


def _to_pool_activity(activity: SystemPoolActivity) -> PoolActivityResponse:
    return PoolActivityResponse.model_validate(
        {
            **_get_common_fields(activity),
            "pool": ActivityPoolResponse(id=activity.object.id, name=activity.object.name),
        }
    )


def _to_user_activity(activity: UserActivity) -> UserActivityResponse:
    return UserActivityResponse.model_validate(
        {**_get_common_fields(activity), "object": to_user_response(activity.object)}
    )


def _to_job_activity(activity: JobActivity) -> JobActivityResponse:
    return JobActivityResponse.model_validate(
        {**_get_common_fields(activity), "job": _to_job(activity.object)}
    )


def _to_recipeset_activity(activity: RecipeSetActivity) -> RecipeSetActivityResponse:
    return RecipeSetActivityResponse.model_validate(
        {
            **_get_common_fields(activity),
            "recipeset": ActivityRecipeSetWithJobResponse(
                id=activity.object.id, t_id=activity.object.t_id, job=_to_job(activity.object.job)
            ),
        }
    )


def _to_recipe_activity(activity: RecipeActivity) -> RecipeActivityResponse:
    return RecipeActivityResponse.model_validate(
        {
            **_get_common_fields(activity),
            "recipe": ActivityRecipeResponse(
                id=activity.object.id,
                t_id=activity.object.t_id,
                whiteboard=activity.object.whiteboard,
                recipeset=ActivityRecipeSetResponse(
                    id=activity.object.recipeset.id, t_id=activity.object.recipeset.t_id
                ),
            ),
        }
    )


def _to_response(activity: Activity) -> ActivityResponse:
    match activity:
        case DistroActivity():
            return _to_distro_activity(activity)
        case DistroTreeActivity():
            return _to_distro_tree_activity(activity)
        case GroupActivity():
            return _to_group_activity(activity)
        case LabControllerActivity():
            return _to_lab_controller_activity(activity)
        case SystemActivity():
            return _to_system_activity(activity)
        case SystemPoolActivity():
            return _to_pool_activity(activity)
        case UserActivity():
            return _to_user_activity(activity)
        case JobActivity():
            return _to_job_activity(activity)
        case RecipeSetActivity():
            return _to_recipeset_activity(activity)
        case RecipeActivity():
            return _to_recipe_activity(activity)
    return OtherActivityResponse.model_validate(_get_common_fields(activity))


def list_activity(query: ActivityListQuery) -> ActivityListResponse:
    """Return one page as a response body."""
    page = ActivityRepository(session).list(query)
    return ActivityListResponse.from_page(
        [_to_response(entry) for entry in page.entries], page, query
    )


@app.route("/activity/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=ActivityListResponse))
def get_activity(query: ActivityListQuery) -> ActivityListResponse:
    """
    Returns a pageable JSON collection of all activity records in Beaker.
    Refer to :ref:`pageable-json-collections`.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the activity.
    ``type``
        Type of the activity record. Possible values are: ``system_activity``,
        ``lab_controller_activity``, ``distro_activity``,
        ``distro_tree_activity``, ``job_activity``, ``recipeset_activity``,
        ``recipe_activity``,``user_activity``, ``group_activity``.
    ``service``
        Service through which the action was performed. Usually this is
        ``XMLRPC``, ``WEBUI``, ``HTTP``, or ``Scheduler``.
    ``created``
        Timestamp at which the activity was recorded.
    ``action``
        Action which was recorded.
    ``field_name``
        Field in the system data which was affected by the action.
    ``old_value``
        Previous value of the field before the action was performed (if applicable).
    ``new_value``
        New value of the field after the action was performed (if applicable).
    """
    return list_activity(query)


def list_distro_activity(query: DistroActivityListQuery) -> DistroActivityListResponse:
    """Return one page as a response body."""
    page = ActivityRepository(session).list_distros(query)
    return DistroActivityListResponse.from_page(
        [_to_distro_activity(entry) for entry in page.entries], page, query
    )


@app.route("/activity/distro", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=DistroActivityListResponse))
def get_distro_activity(query: DistroActivityListQuery) -> DistroActivityListResponse:
    """
    Returns a pageable JSON collection of all distro activity records.

    Supports the same fields for filtering and sorting as
    :http:get:`/activity/`, with the following additions:

    ``distro``
        Name of the distro affected.
    ``distro.name``
        Name of the distro affected.
    """
    return list_distro_activity(query)


def list_distro_tree_activity(query: DistroTreeActivityListQuery) -> DistroTreeActivityListResponse:
    """Return one page as a response body."""
    page = ActivityRepository(session).list_distro_trees(query)
    return DistroTreeActivityListResponse.from_page(
        [_to_distro_tree_activity(entry) for entry in page.entries], page, query
    )


@app.route("/activity/distrotree", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=DistroTreeActivityListResponse))
def get_distro_tree_activity(query: DistroTreeActivityListQuery) -> DistroTreeActivityListResponse:
    """
    Returns a pageable JSON collection of all distro tree activity records.

    Supports the same fields for filtering and sorting as
    :http:get:`/activity/`, with the following additions:

    ``distro_tree.distro``
        Distro name of the tree affected.
    ``distro_tree.distro.name``
        Distro name of the tree affected.
    ``distro_tree.variant``
        Variant of the tree affected.
    ``distro_tree.arch``
        Arch of the tree affected.
    """
    return list_distro_tree_activity(query)


def list_group_activity(query: GroupActivityListQuery) -> GroupActivityListResponse:
    """Return one page as a response body."""
    page = ActivityRepository(session).list_groups(query)
    return GroupActivityListResponse.from_page(
        [_to_group_activity(entry) for entry in page.entries], page, query
    )


@app.route("/activity/group", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=GroupActivityListResponse))
def get_group_activity(query: GroupActivityListQuery) -> GroupActivityListResponse:
    """
    Returns a pageable JSON collection of all group activity records.

    Supports the same fields for filtering and sorting as
    :http:get:`/activity/`, with the following additions:

    ``group``
        Name of the group affected.
    ``group.group_name``
        Name of the group affected.
    """
    return list_group_activity(query)


def list_lab_controller_activity(
    query: LabControllerActivityListQuery,
) -> LabControllerActivityListResponse:
    """Return one page as a response body."""
    page = ActivityRepository(session).list_lab_controllers(query)
    return LabControllerActivityListResponse.from_page(
        [_to_lab_controller_activity(entry) for entry in page.entries], page, query
    )


@app.route("/activity/labcontroller", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=LabControllerActivityListResponse))
def get_lab_controller_activity(
    query: LabControllerActivityListQuery,
) -> LabControllerActivityListResponse:
    """
    Returns a pageable JSON collection of all lab controller activity records.

    Supports the same fields for filtering and sorting as
    :http:get:`/activity/`, with the following additions:

    ``lab_controller``
        FQDN of the lab controller affected.
    ``lab_controller.fqdn``
        FQDN of the lab controller affected.
    """
    return list_lab_controller_activity(query)


def list_systems_activity(query: SystemActivityListQuery) -> SystemActivityListResponse:
    """Return one page as a response body."""
    page = ActivityRepository(session).list_systems(query)
    return SystemActivityListResponse.from_page(
        [_to_system_activity(entry) for entry in page.entries], page, query
    )


@app.route("/activity/system", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=SystemActivityListResponse))
def get_systems_activity(
    query: SystemActivityListQuery,
) -> SystemActivityListResponse:  # distinct from get_system_activity
    """
    Returns a pageable JSON collection of all system activity records.

    Supports the same fields for filtering and sorting as
    :http:get:`/activity/`, with the following additions:

    ``system``
        FQDN of the system affected.
    ``system.fqdn``
        FQDN of the system affected.
    """
    return list_systems_activity(query)


@app.route("/systems/<fqdn>/activity/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=SystemActivityListResponse, errors=(404,)))
def get_system_activity(fqdn: str, query: OneSystemActivityListQuery) -> SystemActivityListResponse:
    """
    Returns a pageable JSON collection of the historical activity records for
    a system. Refer to :ref:`pageable-json-collections`.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the activity.
    ``user``
        Username of the user who performed the action.
    ``user.user_name``
        Username of the user who performed the action.
    ``user.email_address``
        Email address of the user who performed the action.
    ``user.display_name``
        Full display name of the user who performed the action.
    ``service``
        Service through which the action was performed. Usually this is
        ``XMLRPC``, ``WEBUI``, ``HTTP``, or ``Scheduler``.
    ``created``
        Timestamp at which the activity was recorded.
    ``action``
        Action which was recorded.
    ``field_name``
        Field in the system data which was affected by the action.
    ``old_value``
        Previous value of the field before the action was performed (if applicable).
    ``new_value``
        New value of the field after the action was performed (if applicable).
    """
    page = ActivityRepository(session).list_for_system(query, get_system_by_fqdn(fqdn))
    return SystemActivityListResponse.from_page(
        [_to_system_activity(activity) for activity in page.entries], page, query
    )


def list_system_pools_activity(query: PoolActivityListQuery) -> PoolActivityListResponse:
    """Return one page as a response body."""
    page = ActivityRepository(session).list_pools(query)
    return PoolActivityListResponse.from_page(
        [_to_pool_activity(entry) for entry in page.entries], page, query
    )


@app.route("/activity/pool", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=PoolActivityListResponse))
def get_system_pools_activity(query: PoolActivityListQuery) -> PoolActivityListResponse:
    """
    Returns a pageable JSON collection of all system pool activity records.

    Supports the same fields for filtering and sorting as
    :http:get:`/activity/`, with the following additions:

    ``pool``
        Name of the system pool
    ``pool.name``
        Name of the system pool
    ``pool.owner.user_name``
        Username of the pool owner (if the pool is owned by a user rather than
        by a group).
    ``pool.owner.group_name``
        Name of the pool's owning group (if the pool is owned by a group rather
        than by a user).

    """
    return list_system_pools_activity(query)
