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
from bkr.server.app import app
from bkr.server.flask_util import html_page


@html_page(app, "get_activity")
def activity_page():
    return render_template(
        "backgrid.html",
        title="Activity",
        grid_collection_type="Activity",
        grid_collection_data=list_activity(),
        grid_collection_url=request.path,
        grid_view_type="ActivityView",
    )


@html_page(app, "get_distro_activity")
def distro_activity_page():
    return render_template(
        "backgrid.html",
        title="Distro Activity",
        grid_collection_type="Activity",
        grid_collection_data=list_distro_activity(),
        grid_collection_url=request.path,
        grid_view_type="DistroActivityView",
    )


@html_page(app, "get_distro_tree_activity")
def distro_tree_activity_page():
    return render_template(
        "backgrid.html",
        title="Distro Tree Activity",
        grid_collection_type="Activity",
        grid_collection_data=list_distro_tree_activity(),
        grid_collection_url=request.path,
        grid_view_type="DistroTreeActivityView",
    )


@html_page(app, "get_group_activity")
def group_activity_page():
    return render_template(
        "backgrid.html",
        title="Group Activity",
        grid_collection_type="Activity",
        grid_collection_data=list_group_activity(),
        grid_collection_url=request.path,
        grid_view_type="GroupActivityView",
    )


@html_page(app, "get_lab_controller_activity")
def lab_controller_activity_page():
    return render_template(
        "backgrid.html",
        title="Lab Controller Activity",
        grid_collection_type="Activity",
        grid_collection_data=list_lab_controller_activity(),
        grid_collection_url=request.path,
        grid_view_type="LabControllerActivityView",
    )


@html_page(app, "get_systems_activity")
def systems_activity_page():
    return render_template(
        "backgrid.html",
        title="System Activity",
        grid_collection_type="Activity",
        grid_collection_data=list_systems_activity(),
        grid_collection_url=request.path,
        grid_view_type="SystemsActivityView",
    )


@html_page(app, "get_system_pools_activity")
def system_pools_activity_page():
    return render_template(
        "backgrid.html",
        title="System Pool Activity",
        grid_collection_type="Activity",
        grid_collection_data=list_system_pools_activity(),
        grid_collection_url=request.path,
        grid_view_type="SystemPoolActivityView",
    )
