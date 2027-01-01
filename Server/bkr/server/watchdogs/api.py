# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import UTC

from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.model import RecipeResource, VirtResource, Watchdog
from bkr.server.watchdogs.repository import WatchdogRepository
from bkr.server.watchdogs.schemas import (
    OpenStackInstanceResponse,
    WatchdogListQuery,
    WatchdogListResponse,
    WatchdogResponse,
)


def _to_instance_response(resource: RecipeResource | None) -> OpenStackInstanceResponse | None:
    if not isinstance(resource, VirtResource):
        return None
    return OpenStackInstanceResponse(
        id=str(resource.instance_id), floating_ip=str(resource.floating_ip), url=resource.href
    )


def _to_response(watchdog: Watchdog) -> WatchdogResponse:
    assert watchdog.kill_time is not None
    recipe = watchdog.recipe
    resource = recipe.resource
    lab_controller = recipe.recipeset.lab_controller
    task = watchdog.recipetask
    return WatchdogResponse(
        id=watchdog.id,
        job_id=recipe.recipeset.job_id,
        recipe_id=recipe.id,
        system=resource.fqdn if resource else None,
        system_type=resource.type.value if resource else None,
        openstack_instance=_to_instance_response(resource),
        lab_controller=lab_controller.fqdn if lab_controller else None,
        task=task.name if task else None,
        task_id=task.task_id if task else None,
        kill_time=watchdog.kill_time.replace(tzinfo=UTC),
    )


def to_list_response(page: Page[Watchdog], query: WatchdogListQuery) -> WatchdogListResponse:
    """Return the page as a response body."""
    return WatchdogListResponse.from_page(
        [_to_response(watchdog) for watchdog in page.entries], page, query
    )


@app.route("/watchdogs/", methods=["GET"], strict_slashes=False)
@api.validate(resp=ApiResponse(HTTP_200=WatchdogListResponse))
def get_watchdogs(query: WatchdogListQuery) -> WatchdogListResponse:
    return to_list_response(WatchdogRepository(session).list(query), query)
