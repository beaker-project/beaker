# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging

import cherrypy
import kid
import pkg_resources
import time
from turbogears import controllers
from bkr.server import config

import bkr.server.stdvars
from bkr.server import metrics
from bkr.server.reports import Reports
from bkr.server.rpc import _NAMESPACES


log = logging.getLogger("bkr.server.controllers")

# This ridiculous hack gets us an HTML5 doctype in our Kid template output.
config.update({'kid.outputformat': kid.HTMLSerializer(doctype=('html',))})


class Root(controllers.Controller):
    reports = Reports()

    for entry_point in pkg_resources.iter_entry_points('bkr.controllers'):
        controller = entry_point.load()
        log.info('Attaching root extension controller %s as %s',
                 controller, entry_point.name)
        locals()[entry_point.name] = controller
        _NAMESPACES[entry_point.name] = controller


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
