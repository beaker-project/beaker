# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging

import lxml.etree
from flask import jsonify, make_response, redirect, render_template, request
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.api.jobs import list_jobs
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    Conflict409,
    Forbidden403,
    NotFound404,
    auth_required,
    convert_internal_errors,
    read_json_request,
    request_wants_json,
    stringbool,
)
from bkr.server.jobs import service
from bkr.server.junitxml import job_to_junit_xml
from bkr.server.model import Job, System, TaskStatus
from bkr.server.search_redirects import indexed_searches, redirect_to_search, search_term
from bkr.server.util import absolute_url

log = logging.getLogger(__name__)

_SEARCH_FORM_FIELDS = {
    "Group": "group",
    "Id": "id",
    "Owner/Email": "owner_email",
    "Owner/Username": "owner",
    "Product": "product",
    "Result": "result",
    "Status": "status",
    "Tag": "retention_tag",
    "Whiteboard": "whiteboard",
}


def _search_form_terms():
    if request.args.get("simplesearch"):
        return [request.args["simplesearch"]]
    if "jobsearch.quick_search" in request.args:
        table, operation, value = request.args["jobsearch.quick_search"].split("-")
        searches = [{"table": table, "operation": operation, "value": value}]
    else:
        searches = indexed_searches(request.args, "jobsearch")
    return [
        search_term(
            _SEARCH_FORM_FIELDS[search["table"]], search.get("operation"), search.get("value", "")
        )
        for search in searches
        if search.get("table") in _SEARCH_FORM_FIELDS
    ]


def render_jobs_page(title, *criteria):
    with convert_internal_errors():
        terms = _search_form_terms()
    if terms:
        return redirect_to_search(terms)
    return render_template(
        "backgrid.html",
        title=title,
        grid_collection_type="Jobs",
        grid_collection_data=list_jobs(*criteria),
        grid_collection_url=request.path,
        grid_view_type="JobsView",
    )


def redirect_to_jobs(message):
    """Return a redirect to the job list, which shows the message."""
    response = redirect(absolute_url("/jobs/"))
    response.set_cookie("tg_flash", message)
    return response


def _get_job_by_id(id):
    """Get job by ID, reporting HTTP 404 if the job is not found"""
    try:
        return Job.by_id(id)
    except NoResultFound:
        raise NotFound404("Job not found")


@app.route("/jobs/<int:id>", methods=["GET"])
def get_job(id):
    """
    Provides detailed information about a job in JSON format.

    :param id: ID of the job.
    """
    try:
        job = _get_job_by_id(id)
    except NotFound404:
        if request_wants_json():
            raise
        return redirect_to_jobs("Invalid job id %s" % id)
    if request_wants_json():
        return jsonify(job.__json__())
    return render_template(
        "job.html",
        title=job.t_id,  # N.B. JobHeaderView in JS updates the page title
        job=job,
    )


@app.route("/jobs/<int:id>.xml", methods=["GET"])
def job_xml(id):
    """
    Returns the job in Beaker results XML format.

    :status 200: The job xml file was successfully generated.
    """
    job = _get_job_by_id(id)
    include_logs = request.args.get("include_logs", type=stringbool, default=True)
    xmlstr = lxml.etree.tostring(
        job.to_xml(clone=False, include_logs=include_logs), pretty_print=True, encoding="utf8"
    )
    response = make_response(xmlstr)
    response.status_code = 200
    response.headers.add("Content-Type", "text/xml; charset=utf-8")
    return response


@app.route("/jobs/<int:id>.junit.xml", methods=["GET"])
def job_junit_xml(id):
    """
    Returns the job in JUnit-compatible XML format.
    """
    job = _get_job_by_id(id)
    response = make_response(job_to_junit_xml(job))
    response.status_code = 200
    response.headers.add("Content-Type", "text/xml; charset=utf-8")
    return response


@app.route("/jobs/<int:id>/activity/", methods=["GET"])
def get_job_activity(id):
    """
    Returns a JSON array of the historical activity records for a job.
    """
    # Not a "pageable JSON collection" like other activity APIs, because there
    # is typically zero or a very small number of activity entries for any
    # given job.
    # Also note this returns both JobActivity as well as RecipeSetActivity for
    # the recipe sets in the job.
    job = _get_job_by_id(id)
    return jsonify({"entries": job.all_activity})


@app.route("/jobs/<int:id>/status", methods=["POST"])
@auth_required
def update_job_status(id):
    """
    Updates the status of a job. The request must be :mimetype:`application/json`.

    Currently the only allowed value for status is 'Cancelled', which has the
    effect of cancelling all recipes in the job that have not finished yet.

    :param id: Job's id
    :jsonparam string status: The new status. Must be 'Cancelled'.
    :jsonparam string msg: A message describing the reason for updating the status.
    """
    job = _get_job_by_id(id)
    if not job.can_cancel(identity.current.user):
        raise Forbidden403("Cannot update job status")
    data = read_json_request(request)
    if "status" not in data:
        raise BadRequest400("Missing status")
    status = TaskStatus.from_string(data["status"])
    msg = data.get("msg", None) or None
    if status != TaskStatus.cancelled:
        raise BadRequest400('Status must be "Cancelled"')
    with convert_internal_errors():
        job.record_activity(
            user=identity.current.user, service="HTTP", field="Status", action="Cancelled"
        )
        job.cancel(msg=msg)
    return "", 204


@app.route("/jobs/+inventory", methods=["POST"])
@auth_required
def submit_inventory_job():
    """
    Submit a inventory job with the most suitable distro selected automatically.

    Returns a dictionary consisting of the job_id, recipe_id, status (recipe status)
    and the job XML. If ``dryrun`` is set to ``True`` in the request, the first three
    are set to ``None``.

    :jsonparam string fqdn: Fully-qualified domain name for the system.
    :jsonparam bool dryrun: If True, do not submit the job
    """
    if "fqdn" not in request.json:
        raise BadRequest400("Missing the fqdn parameter")
    fqdn = request.json["fqdn"]
    if "dryrun" in request.json:
        dryrun = request.json["dryrun"]
    else:
        dryrun = False
    try:
        system = System.by_fqdn(fqdn, identity.current.user)
    except DatabaseLookupError:
        raise BadRequest400("System not found: %s" % fqdn)
    if not dryrun and system.find_current_hardware_scan_recipe():
        raise Conflict409("Hardware scanning already in progress")
    distro = system.distro_tree_for_inventory()
    if not distro:
        raise BadRequest400(
            "Could not find a compatible distro for hardware scanning available to this system"
        )
    with convert_internal_errors():
        job_xml = service.submit_inventory_job(
            session,
            user=identity.current.user,
            system=system,
            distro_tree=distro,
            whiteboard="Update Inventory for %s" % fqdn,
            dryrun=dryrun,
        )
    r = {}
    if not dryrun:
        r = system.find_current_hardware_scan_recipe().__json__()
    else:
        r = {
            "recipe_id": None,
            "status": None,
            "job_id": None,
        }
    r["job_xml"] = job_xml
    r = jsonify(r)
    return r
