# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging
from importlib.resources import files

from flask import jsonify, request
from flask.typing import ResponseReturnValue
from lxml import etree

from bkr.common.bexceptions import BX
from bkr.server import identity
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.core.errors import DomainError
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    UnsupportedMediaType415,
    auth_required,
    convert_internal_errors,
    stringbool,
)
from bkr.server.jobs import service
from bkr.server.jobs.schemas import (
    SubmitInventoryJobRequest,
    SubmitInventoryJobResponse,
    UpdateJobRequest,
    UpdateJobResponse,
)
from bkr.server.jobs.xml import parse_job_xml
from bkr.server.model import Job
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
