# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import re

import cherrypy
import kid
import lxml.etree
import pkg_resources
import rdflib.graph
import time
from cherrypy import response
from flask import redirect as flask_redirect
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import subqueryload
from sqlalchemy.orm.exc import NoResultFound
from turbogears import expose, flash
from turbogears import redirect
from bkr.server import config

import bkr
import bkr.server.rdf
import bkr.server.recipes
import bkr.server.search_utility as su
import bkr.server.stdvars
from bkr.server import metrics, identity
from bkr.server.api.system_excluded_families import list_excluded_families
from bkr.server.api.system_install_options import list_install_options
from bkr.server.api.system_key_values import list_key_values
from bkr.server.api.system_lab_info import describe_lab_info
from bkr.server.app import app
from bkr.server.rpc.authentication import Auth
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.rpc.distros import Distros
from bkr.server.rpc.distrotrees import DistroTrees
from bkr.server.rpc.group import Groups
from bkr.server.legacy.jobs import Jobs
from bkr.server.rpc.labcontroller import LabControllers
from bkr.server.model import (TaskBase, System,
                              OSMajor, DistroTree, Arch, TaskPriority,
                              RecipeSet, User,
                              LabController, DistroTag)
from bkr.server.legacy.preferences import Preferences
from bkr.server.legacy.recipes import Recipes
from bkr.server.legacy.recipesets import RecipeSets
from bkr.server.reports import Reports
from bkr.server.rpc.reserve_workflow import ReserveWorkflow
from bkr.server.rpc.root import Root as RootRPC
from bkr.server.system_action import SystemAction as SystemActionController
from bkr.server.legacy.systems import SystemsController
from bkr.server.legacy.task_actions import TaskActions
from bkr.server.legacy.tasks import Tasks
from bkr.server.rpc.user import Users
from bkr.server.util import absolute_url, url
from bkr.server.rpc.watchdogs import Watchdogs
from bkr.server.widgets import SystemDetails
from bkr.server.xmlrpccontroller import RPCRoot


log = logging.getLogger("bkr.server.controllers")

# This ridiculous hack gets us an HTML5 doctype in our Kid template output.
config.update({'kid.outputformat': kid.HTMLSerializer(doctype=('html',))})


class Arches:
    @expose(format='json')
    def by_name(self, name):
        name = name.lower()
        search = Arch.list_by_name(name)
        arches = [match.arch for match in search]
        return dict(arches=arches)


class Root(RPCRoot, RootRPC):
    groups = Groups()
    labcontrollers = LabControllers()
    distros = Distros()
    distrotrees = DistroTrees()
    users = Users()
    arches = Arches()
    auth = Auth()
    jobs = Jobs()
    recipesets = RecipeSets()
    recipes = Recipes()
    tasks = Tasks()
    taskactions = TaskActions()
    reports = Reports()
    reserveworkflow = ReserveWorkflow()
    watchdogs = Watchdogs()
    system_action = SystemActionController()
    systems = SystemsController()
    prefs = Preferences()

    for entry_point in pkg_resources.iter_entry_points('bkr.controllers'):
        controller = entry_point.load()
        log.info('Attaching root extension controller %s as %s',
                 controller, entry_point.name)
        locals()[entry_point.name] = controller

    system_details = SystemDetails()

    @expose(format='json')
    def get_search_options_recipe(self, table_field, *args, **kw):
        return su.Recipe.search.get_search_options(table_field, *args, **kw)

    @expose(format='json')
    def get_search_options_job(self, table_field, *args, **kw):
        return su.Job.search.get_search_options(table_field, *args, **kw)

    @expose(format='json')
    def get_fields(self, table_name):
        return dict(fields=System.get_fields(table_name))

    @expose(format='json')
    def get_installoptions(self, system_id=None, distro_tree_id=None):
        try:
            system = System.by_id(system_id, identity.current.user)
        except NoResultFound:
            return dict(ks_meta=None)
        try:
            distro_tree = DistroTree.by_id(distro_tree_id)
        except NoResultFound:
            return dict(ks_meta=None)
        install_options = system.manual_provision_install_options(distro_tree)
        return install_options.as_strings()

    @expose(format='json')
    def change_priority_recipeset(self, priority, recipeset_id):
        user = identity.current.user
        if not user:
            return {'success': None, 'msg': 'Must be logged in'}

        try:
            recipeset = RecipeSet.by_id(recipeset_id)
        except NoResultFound as e:
            log.error('No rows returned for recipeset_id %s in change_priority_recipeset:%s' % (
                recipeset_id, e))
            return {'success': None, 'msg': 'RecipeSet is not valid'}

        try:
            priority = TaskPriority.from_string(priority)
        except ValueError:
            log.exception('Invalid priority')
            return {'success': None, 'msg': 'Priority not found',
                    'current_priority': recipeset.priority.value}

        if priority not in recipeset.allowed_priorities(user):
            return {'success': None, 'msg': 'Insufficient privileges for that priority',
                    'current_priority': recipeset.priority.value}

        old_priority = recipeset.priority.value if recipeset.priority else None
        recipeset.priority = priority
        recipeset.record_activity(user=identity.current.user, service=u'WEBUI',
                                  field=u'Priority', action=u'Changed', old=old_priority,
                                  new=priority.value)
        return {'success': True}

    def _history_search(self, activity, **kw):
        history_search = su.History.search(activity)
        for search in kw['historysearch']:
            col = search['table']
            history_search.append_results(search['value'], col, search['operation'], **kw)
        return history_search.return_results()

    def histories(self, activity, **kw):

        return_dict = {}
        if 'simplesearch' in kw:
            simplesearch = kw['simplesearch']
            kw['historysearch'] = [{'table': 'Field Name',
                                    'operation': 'contains',
                                    'value': kw['simplesearch']}]

        else:
            simplesearch = None
        return_dict.update({'simplesearch': simplesearch})

        if kw.get("historysearch"):
            searchvalue = kw['historysearch']
            activities_found = self._history_search(activity, **kw)
            return_dict.update({'activities_found': activities_found})
            return_dict.update({'searchvalue': searchvalue})
        return return_dict

    @expose(format='json')
    def by_fqdn(self, input):
        input = input.lower()
        search = System.list_by_fqdn(input, identity.current.user).all()
        matches = [match.fqdn for match in search]
        return dict(matches=matches)

    @expose(template="bkr.server.templates.system")
    def _view_system_as_html(self, fqdn=None, **kw):
        if fqdn:
            try:
                system = System.by_fqdn(fqdn, identity.current.user)
            except DatabaseLookupError:
                flash(u"Unable to find %s" % fqdn)
                redirect("/")
        elif kw.get('id'):
            try:
                system = System.by_id(kw['id'], identity.current.user)
            except InvalidRequestError:
                flash(u"Unable to find system with id of %s" % kw['id'])
                redirect("/")
        else:
            flash(u"No given system to view")
            redirect("/")
        our_user = identity.current.user
        if our_user:
            readonly = not system.can_edit(our_user)
            is_user = (system.user == our_user)
            has_loan = (system.loaned == our_user)
            can_reserve = system.can_reserve(our_user)
        else:
            readonly = True
            is_user = False
            has_loan = False
            can_reserve = False
        title = system.fqdn
        distro_picker_options = {
            'tag': [tag.tag for tag in DistroTag.used()],
            'osmajor': [osmajor.osmajor for osmajor in
                        OSMajor.ordered_by_osmajor(OSMajor.in_lab(system.lab_controller))],
        }

        return dict(
            title=title,
            readonly=readonly,
            value=system,
            key_values=list_key_values(system),
            # Lab Info is deprecated, only show it if the system has existing data
            lab_info=describe_lab_info(system) if system.labinfo else None,
            excluded_families=list_excluded_families(system),
            install_options=list_install_options(system),
            families=[{'osmajor': osmajor.osmajor,
                       'osminors': [osversion.osminor or u'' for osversion in osmajor.osversions]}
                      for osmajor in OSMajor.ordered_by_osmajor(
                          OSMajor.query.options(subqueryload(OSMajor.osversions)))],
            details_widget=self.system_details,
            distro_picker_options=distro_picker_options,
        )

    _view_system_as_html.exposed = False  # exposed indirectly by view()

    def _view_system_as_rdf(self, fqdn, **kwargs):
        try:
            system = System.by_fqdn(fqdn, identity.current.user)
        except DatabaseLookupError:
            raise cherrypy.NotFound(fqdn)
        graph = rdflib.graph.Graph()
        bkr.server.rdf.describe_system(system, graph)
        bkr.server.rdf.bind_namespaces(graph)
        if kwargs['tg_format'] == 'turtle':
            cherrypy.response.headers['Content-Type'] = 'application/x-turtle'
            return graph.serialize(format='turtle')
        else:
            cherrypy.response.headers['Content-Type'] = 'application/rdf+xml'
            return graph.serialize(format='pretty-xml')

    @cherrypy.expose
    def view(self, fqdn=None, **kwargs):
        if isinstance(fqdn, str):
            fqdn = fqdn.decode('utf8')  # for virtual paths like /view/asdf.example.com
        # XXX content negotiation too?
        tg_format = kwargs.get('tg_format', 'html')
        if tg_format in ('rdfxml', 'turtle'):
            return self._view_system_as_rdf(fqdn, **kwargs)
        else:
            return self._view_system_as_html(fqdn, **kwargs)

    @expose()
    def to_xml(self, taskid, to_screen=False, pretty=True, *args, **kw):
        try:
            task = TaskBase.get_by_t_id(taskid)
        except Exception:
            flash('Invalid Task: %s' % taskid)
            redirect(url('/'))
        xml_text = lxml.etree.tostring(task.to_xml(), pretty_print=pretty, encoding='utf8')

        if to_screen:  # used for testing contents of XML
            cherrypy.response.headers['Content-Disposition'] = ''
            cherrypy.response.headers['Content-Type'] = 'text/plain; charset=utf-8'
        else:
            cherrypy.response.headers[
                'Content-Disposition'] = 'attachment; filename=%s.xml' % taskid
            cherrypy.response.headers['Content-Type'] = 'text/xml; charset=utf-8'

        return xml_text

    @expose(template='bkr.server.templates.forbidden')
    def forbidden(self, reason=None, **kwargs):
        response.status = 403
        return dict(reason=reason)

    @expose(template="bkr.server.templates.login")
    def login(self, forward_url=None, **kwargs):
        if not forward_url or not re.match("^/[a-zA-Z0-9]", forward_url):
            forward_url = url('/')
        # If the container is doing authentication for us, we might have
        # already been authenticated through REMOTE_USER.
        if not identity.current.anonymous:
            raise cherrypy.HTTPRedirect(forward_url)
        # Is this a login attempt?
        if cherrypy.request.method == 'POST':
            user = User.by_user_name(kwargs.get('user_name'))
            if user is not None and user.can_log_in() and \
                    user.check_password(kwargs.get('password')):
                # Attempt successful
                identity.set_authentication(user)
                raise cherrypy.HTTPRedirect(forward_url)
            else:
                msg = ('The credentials you supplied were not correct or did not grant access to this resource.')
        else:
            msg = 'Please log in.'
        response.status = 403
        return dict(message=msg, action='', forward_url=forward_url)

    @expose()
    def logout(self):
        identity.clear_authentication()
        raise redirect("/")

    @expose()
    def robots_txt(self):
        return "User-agent: *\nDisallow: /\n"


@app.route('/favicon.ico', methods=['GET'])
def favicon_ico():
    return flask_redirect(absolute_url('/assets/favicon.ico'))


_startup_time = None


def startup_time_start():
    global _startup_time
    _startup_time = time.time()


def startup_time_end():
    duration = time.time() - _startup_time
    log.info('Server startup in %s seconds' % duration)
    metrics.measure('durations.cherrypy_startup', duration)
    metrics.increment('counters.cherrypy_startup')


cherrypy.server.on_start_server_list.insert(0, startup_time_start)
cherrypy.server.on_start_server_list.append(startup_time_end)
