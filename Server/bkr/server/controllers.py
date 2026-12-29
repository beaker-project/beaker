# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import re

import cherrypy
import kid
import pkg_resources
import time
from cherrypy import response
from turbogears import expose
from turbogears import redirect
from bkr.server import config

import bkr.server.stdvars
from bkr.server import metrics, identity
from bkr.server.rpc.authentication import Auth
from bkr.server.rpc.distros import Distros
from bkr.server.rpc.distrotrees import DistroTrees
from bkr.server.rpc.group import Groups
from bkr.server.rpc.jobs import Jobs
from bkr.server.rpc.labcontroller import LabControllers
from bkr.server.model import User
from bkr.server.rpc.prefs import Preferences
from bkr.server.rpc.recipes import Recipes
from bkr.server.reports import Reports
from bkr.server.rpc.recipesets import RecipeSets
from bkr.server.rpc.reserve_workflow import ReserveWorkflow
from bkr.server.rpc.root import Root as RootRPC
from bkr.server.rpc.systems import SystemsController
from bkr.server.rpc.taskactions import TaskActions
from bkr.server.rpc.tasks import Tasks
from bkr.server.rpc.user import Users
from bkr.server.util import url
from bkr.server.rpc.watchdogs import Watchdogs
from bkr.server.xmlrpccontroller import RPCRoot


log = logging.getLogger("bkr.server.controllers")

# This ridiculous hack gets us an HTML5 doctype in our Kid template output.
config.update({'kid.outputformat': kid.HTMLSerializer(doctype=('html',))})


class Root(RPCRoot, RootRPC):
    groups = Groups()
    labcontrollers = LabControllers()
    distros = Distros()
    distrotrees = DistroTrees()
    users = Users()
    auth = Auth()
    jobs = Jobs()
    recipesets = RecipeSets()
    recipes = Recipes()
    tasks = Tasks()
    taskactions = TaskActions()
    reports = Reports()
    reserveworkflow = ReserveWorkflow()
    watchdogs = Watchdogs()
    systems = SystemsController()
    prefs = Preferences()

    for entry_point in pkg_resources.iter_entry_points('bkr.controllers'):
        controller = entry_point.load()
        log.info('Attaching root extension controller %s as %s',
                 controller, entry_point.name)
        locals()[entry_point.name] = controller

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
