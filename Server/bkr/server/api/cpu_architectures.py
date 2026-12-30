# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import jsonify

from bkr.server.app import app
from bkr.server.flask_util import json_collection
from bkr.server.model import Arch


def _serialize_arch(arch):
    return {
        "id": arch.id,
        "arch": arch.arch,
    }


def list_cpu_architectures():
    """Return one page of CPU architectures, filtered and sorted by the query string."""
    query = Arch.query.order_by(Arch.arch)
    result = json_collection(
        query,
        columns={
            "id": Arch.id,
            "arch": Arch.arch,
        },
    )
    result["entries"] = [_serialize_arch(arch) for arch in result["entries"]]
    return result


@app.route("/cpu-architectures", methods=["GET"])
def get_cpu_architectures():
    return jsonify(list_cpu_architectures())
