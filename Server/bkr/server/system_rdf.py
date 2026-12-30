# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
RDF descriptions of a system, as used by the Beaker client. The same URL
also serves the system page.
"""

import rdflib.graph
from flask import Response, request

from bkr.server import identity, rdf
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.flask_util import NotFound404
from bkr.server.model import System

RDF_FORMATS = {
    "rdfxml": ("pretty-xml", "application/rdf+xml"),
    "turtle": ("turtle", "application/x-turtle"),
}


@app.route("/view/<fqdn>", methods=["GET"], strict_slashes=False)
def view_system(fqdn):
    tg_format = request.args.get("tg_format")
    if tg_format not in RDF_FORMATS:
        from bkr.server.system_page import render_system_page

        return render_system_page(fqdn)
    try:
        system = System.by_fqdn(fqdn, identity.current.user)
    except DatabaseLookupError:
        raise NotFound404("System not found")
    graph = rdflib.graph.Graph()
    rdf.describe_system(system, graph)
    rdf.bind_namespaces(graph)
    rdflib_format, mimetype = RDF_FORMATS[tg_format]
    return Response(graph.serialize(format=rdflib_format), mimetype=mimetype)
