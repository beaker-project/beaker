# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import render_template, request

from bkr.server.activities.api import (
    list_activity,
    list_distro_activity,
    list_distro_tree_activity,
    list_group_activity,
    list_lab_controller_activity,
    list_system_pools_activity,
    list_systems_activity,
)
from bkr.server.activities.schemas import (
    ActivityListQuery,
    DistroActivityListQuery,
    DistroTreeActivityListQuery,
    GroupActivityListQuery,
    LabControllerActivityListQuery,
    PoolActivityListQuery,
    SystemActivityListQuery,
)
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.flask_util import html_page


@html_page(app, "get_activity")
@pages.validate()
def activity_page(query: ActivityListQuery):
    activities = list_activity(query.with_default_page_size(20))
    return render_template(
        "backgrid.html",
        title="Activity",
        grid_collection_type="Activity",
        grid_collection_data=activities.model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="ActivityView",
    )


@html_page(app, "get_distro_activity")
@pages.validate()
def distro_activity_page(query: DistroActivityListQuery):
    activities = list_distro_activity(query.with_default_page_size(20))
    return render_template(
        "backgrid.html",
        title="Distro Activity",
        grid_collection_type="Activity",
        grid_collection_data=activities.model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="DistroActivityView",
    )


@html_page(app, "get_distro_tree_activity")
@pages.validate()
def distro_tree_activity_page(query: DistroTreeActivityListQuery):
    activities = list_distro_tree_activity(query.with_default_page_size(20))
    return render_template(
        "backgrid.html",
        title="Distro Tree Activity",
        grid_collection_type="Activity",
        grid_collection_data=activities.model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="DistroTreeActivityView",
    )


@html_page(app, "get_group_activity")
@pages.validate()
def group_activity_page(query: GroupActivityListQuery):
    activities = list_group_activity(query.with_default_page_size(20))
    return render_template(
        "backgrid.html",
        title="Group Activity",
        grid_collection_type="Activity",
        grid_collection_data=activities.model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="GroupActivityView",
    )


@html_page(app, "get_lab_controller_activity")
@pages.validate()
def lab_controller_activity_page(query: LabControllerActivityListQuery):
    activities = list_lab_controller_activity(query.with_default_page_size(20))
    return render_template(
        "backgrid.html",
        title="Lab Controller Activity",
        grid_collection_type="Activity",
        grid_collection_data=activities.model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="LabControllerActivityView",
    )


@html_page(app, "get_systems_activity")
@pages.validate()
def systems_activity_page(query: SystemActivityListQuery):
    activities = list_systems_activity(query.with_default_page_size(20))
    return render_template(
        "backgrid.html",
        title="System Activity",
        grid_collection_type="Activity",
        grid_collection_data=activities.model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="SystemsActivityView",
    )


@html_page(app, "get_system_pools_activity")
@pages.validate()
def system_pools_activity_page(query: PoolActivityListQuery):
    activities = list_system_pools_activity(query.with_default_page_size(20))
    return render_template(
        "backgrid.html",
        title="System Pool Activity",
        grid_collection_type="Activity",
        grid_collection_data=activities.model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="SystemPoolActivityView",
    )
