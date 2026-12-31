# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import Response, jsonify
from flask.typing import ResponseReturnValue

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.validation import api
from bkr.server.database import session
from bkr.server.flask_util import auth_required
from bkr.server.jobs import service
from bkr.server.jobs.schemas import UpdateJobRequest


@app.route("/jobs/<int:id>", methods=["PATCH"])
@auth_required
@api.validate()
def update_job(id: int, json: UpdateJobRequest) -> Response:
    job = service.update_job(session, id, json, user=identity.current.user)
    return jsonify(job.__json__())


@app.route("/jobs/<int:id>", methods=["DELETE"])
@auth_required
def delete_job(id: int) -> ResponseReturnValue:
    service.delete_job(session, id, user=identity.current.user)
    return "", 204
