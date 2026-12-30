# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
Atom feeds of systems, as used by the Beaker client. The same URLs also
serve the web UI pages.
"""

import lxml.etree
from flask import Response, request
from formencode.variabledecode import variable_decode
from lxml.builder import ElementMaker

from bkr.server import search_utility as su
from bkr.server.api.systems import search_systems
from bkr.server.app import app
from bkr.server.flask_util import auth_required, convert_internal_errors
from bkr.server.model import System
from bkr.server.needpropertyxml import XmlHost
from bkr.server.system_list import render_systems_page
from bkr.server.util import absolute_url

ATOM_NAMESPACE = "http://www.w3.org/2005/Atom"
E = ElementMaker(namespace=ATOM_NAMESPACE, nsmap={None: ATOM_NAMESPACE})

SORT_COLUMNS = {
    "fqdn": System.fqdn,
    "date_added": System.date_added,
    "date_modified": System.date_modified,
}


def requested_searches(args):
    if "quick_search" in args:
        table, operation, value = args["quick_search"].split("-")
        return [{"table": table, "operation": operation, "value": value}]
    if "simplesearch" in args:
        return [{"table": "System/Name", "operation": "contains", "value": args["simplesearch"]}]
    if "type" in args:
        return [{"table": "System/Type", "operation": "is", "value": args["type"]}]
    return args.get("systemsearch", [])


def _filter_systems(query, args):
    if args.get("xmlsearch"):
        query = XmlHost.from_string("<and>%s</and>" % args["xmlsearch"]).apply_filter(query)
    searches = requested_searches(args)
    if not searches:
        return query
    system_search = su.System.search(query)
    for search in searches:
        class_name, column = search["table"].split("/")
        extra = {}
        if class_name == "Key":
            extra["keyvalue"] = search["keyvalue"]
        system_search.append_results(
            system_search.translate_name_to_class(class_name),
            search.get("value", ""),
            column,
            search["operation"],
            **extra,
        )
    return system_search.return_results()


def _sort_and_limit(query, args):
    order = args.get("list_tgp_order", "fqdn")
    column = SORT_COLUMNS.get(order.lstrip("-"), System.fqdn)
    query = query.order_by(column.desc() if order.startswith("-") else column)
    limit = int(args.get("list_tgp_limit", 20))
    if limit > 0:
        page = int(args.get("list_tgp_no", 1))
        query = query.limit(limit).offset((page - 1) * limit)
    return query


def _system_entry(system):
    system_url = absolute_url(system.href)
    entry = E.entry(E.id(system_url), E.published(system.date_added.isoformat()))
    if system.date_modified:
        entry.append(E.updated(system.date_modified.isoformat()))
    entry.extend(
        [
            E.title(system.fqdn, type="text"),
            E.link(rel="alternate", type="text/html", href=system_url),
            E.link(
                rel="alternate",
                type="application/rdf+xml",
                href=absolute_url(system.href + "?tg_format=rdfxml"),
            ),
            E.link(
                rel="alternate",
                type="application/x-turtle",
                href=absolute_url(system.href + "?tg_format=turtle"),
            ),
        ]
    )
    return entry


def _wants_atom():
    tg_format = request.args.get("tg_format")
    if tg_format:
        return tg_format == "atom"
    return (
        request.accept_mimetypes.best_match(["text/html", "application/atom+xml"])
        == "application/atom+xml"
    )


def _systems_response(title, scope):
    args = variable_decode(request.args.to_dict())
    if not _wants_atom():
        with convert_internal_errors():
            searches = requested_searches(args)
        return render_systems_page(title, scope, searches)
    return _systems_feed(title, search_systems(scope, args.get("q")), args)


def _systems_feed(title, query, args):
    with convert_internal_errors():
        systems = _sort_and_limit(_filter_systems(query, args), args).all()
    feed = E.feed(
        E.title(title, type="text"),
        E.id(request.url),
        E.link(rel="self", type="application/atom+xml", href=request.url),
    )
    feed.extend([_system_entry(system) for system in systems])
    return Response(
        lxml.etree.tostring(feed, xml_declaration=True, encoding="utf-8"),
        mimetype="application/atom+xml",
    )


@app.route("/", methods=["GET"])
def all_systems():
    return _systems_response("Systems", "all")


@app.route("/available/", methods=["GET"], strict_slashes=False)
@auth_required
def available_systems():
    return _systems_response("Available Systems", "available")


@app.route("/free/", methods=["GET"], strict_slashes=False)
@auth_required
def free_systems():
    return _systems_response("Free Systems", "free")


@app.route("/removed/", methods=["GET"], strict_slashes=False)
def removed_systems():
    return _systems_response("Removed Systems", "removed")


@app.route("/mine/", methods=["GET"], strict_slashes=False)
@auth_required
def my_systems():
    return _systems_response("My Systems", "mine")
