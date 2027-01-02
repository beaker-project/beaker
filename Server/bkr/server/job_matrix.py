# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import render_template, request

from bkr.server.api.job_matrix import list_job_whiteboards
from bkr.server.app import app


@app.route("/matrix/", methods=["GET"])
def job_matrix_page():
    return render_template(
        "job_matrix.html",
        title="Job Matrix Report",
        whiteboards=list_job_whiteboards(request.args.get("filter"))["entries"],
    )
