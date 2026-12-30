# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import mimetypes
import os

from flask import send_from_directory

import bkr.common
from bkr.server import config
from bkr.server.app import app


@app.route("/<any(logs, rpms, repos, harness):directory>/<path:filename>", methods=["GET"])
def get_static_file(directory, filename):
    return send_from_directory(
        os.path.abspath(config.get("basepath.%s" % directory)),
        filename,
        mimetype=mimetypes.guess_type(filename)[0] or "text/plain",
    )


@app.route("/schema/<path:filename>", methods=["GET"])
def get_schema(filename):
    return send_from_directory(
        os.path.join(os.path.dirname(os.path.abspath(bkr.common.__file__)), "schema"),
        filename,
        mimetype="text/xml" if filename.endswith(".rng") else "text/plain",
    )
