# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
Atom feeds of systems and RDF descriptions of a system, as used by the
Beaker client. On Python 2 the same URLs are served by the legacy web UI.
"""

import lxml.etree
import rdflib.graph
from flask import Response, abort, redirect, request
from formencode.variabledecode import variable_decode
from lxml.builder import ElementMaker
from six.moves import urllib

from bkr.server import identity, rdf
from bkr.server import search_utility as su
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.flask_util import NotFound404, auth_required, \
    convert_internal_errors
from bkr.server.model import System, SystemStatus
from bkr.server.needpropertyxml import XmlHost
from bkr.server.util import absolute_url

ATOM_NAMESPACE = 'http://www.w3.org/2005/Atom'
E = ElementMaker(namespace=ATOM_NAMESPACE, nsmap={None: ATOM_NAMESPACE})

RDF_FORMATS = {
    'rdfxml': ('pretty-xml', 'application/rdf+xml'),
    'turtle': ('turtle', 'application/x-turtle'),
}

SORT_COLUMNS = {
    'fqdn': System.fqdn,
    'date_added': System.date_added,
    'date_modified': System.date_modified,
}


def _requested_searches(args):
    if 'quick_search' in args:
        table, operation, value = args['quick_search'].split('-')
        return [{'table': table, 'operation': operation, 'value': value}]
    if 'simplesearch' in args:
        return [{'table': 'System/Name', 'operation': 'contains',
                 'value': args['simplesearch']}]
    if 'type' in args:
        return [{'table': 'System/Type', 'operation': 'is',
                 'value': args['type']}]
    return args.get('systemsearch', [])


def _filter_systems(query, args):
    if args.get('xmlsearch'):
        query = XmlHost.from_string('<and>%s</and>' % args['xmlsearch'])\
            .apply_filter(query)
    searches = _requested_searches(args)
    if not searches:
        return query
    system_search = su.System.search(query)
    for search in searches:
        class_name, column = search['table'].split('/')
        extra = {}
        if class_name == 'Key':
            extra['keyvalue'] = search['keyvalue']
        system_search.append_results(
            system_search.translate_name_to_class(class_name),
            search.get('value', ''), column, search['operation'], **extra)
    return system_search.return_results()


def _sort_and_limit(query, args):
    order = args.get('list_tgp_order', 'fqdn')
    column = SORT_COLUMNS.get(order.lstrip('-'), System.fqdn)
    query = query.order_by(column.desc() if order.startswith('-') else column)
    limit = int(args.get('list_tgp_limit', 20))
    if limit > 0:
        page = int(args.get('list_tgp_no', 1))
        query = query.limit(limit).offset((page - 1) * limit)
    return query


def _system_entry(system):
    system_url = absolute_url(system.href)
    entry = E.entry(
        E.id(system_url),
        E.published(system.date_added.isoformat()))
    if system.date_modified:
        entry.append(E.updated(system.date_modified.isoformat()))
    entry.extend([
        E.title(system.fqdn, type='text'),
        E.link(rel='alternate', type='text/html', href=system_url),
        E.link(rel='alternate', type='application/rdf+xml',
               href=absolute_url(system.href + '?tg_format=rdfxml')),
        E.link(rel='alternate', type='application/x-turtle',
               href=absolute_url(system.href + '?tg_format=turtle')),
    ])
    return entry


def _systems_feed(title, query):
    if request.args.get('tg_format') != 'atom':
        abort(404)
    args = variable_decode(request.args.to_dict())
    with convert_internal_errors():
        systems = _sort_and_limit(_filter_systems(query, args), args).all()
    feed = E.feed(
        E.title(title, type='text'),
        E.id(request.url),
        E.link(rel='self', type='application/atom+xml', href=request.url))
    feed.extend([_system_entry(system) for system in systems])
    return Response(
        lxml.etree.tostring(feed, xml_declaration=True, encoding='utf-8'),
        mimetype='application/atom+xml')


def _reservable_systems():
    user = identity.current.user
    return System.all(user)\
        .filter(System.can_reserve(user))\
        .filter(System.status.in_([SystemStatus.automated, SystemStatus.manual]))


@app.route('/', methods=['GET'])
def all_systems_feed():
    return _systems_feed(u'Systems', System.all(identity.current.user)
                         .filter(System.status != SystemStatus.removed))


@app.route('/available', methods=['GET'])
@auth_required
def available_systems_feed():
    return _systems_feed(u'Available Systems', _reservable_systems())


@app.route('/free', methods=['GET'])
@auth_required
def free_systems_feed():
    return _systems_feed(u'Free Systems', _reservable_systems()
                         .filter(System.is_free(identity.current.user)))


@app.route('/removed', methods=['GET'])
def removed_systems_feed():
    return _systems_feed(u'Removed Systems', System.all(identity.current.user)
                         .filter(System.status == SystemStatus.removed))


@app.route('/mine', methods=['GET'])
@auth_required
def my_systems_feed():
    return _systems_feed(u'My Systems', System.mine(identity.current.user)
                         .filter(System.status != SystemStatus.removed))


@app.route('/view/<fqdn>', methods=['GET'])
def view_system(fqdn):
    tg_format = request.args.get('tg_format')
    if tg_format not in RDF_FORMATS:
        return redirect(absolute_url(
            '/systems/%s/' % urllib.parse.quote(fqdn.encode('utf8'), '')))
    try:
        system = System.by_fqdn(fqdn, identity.current.user)
    except DatabaseLookupError:
        raise NotFound404('System not found')
    graph = rdflib.graph.Graph()
    rdf.describe_system(system, graph)
    rdf.bind_namespaces(graph)
    rdflib_format, mimetype = RDF_FORMATS[tg_format]
    return Response(graph.serialize(format=rdflib_format), mimetype=mimetype)
