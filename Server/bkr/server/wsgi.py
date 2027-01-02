# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

"""
WSGI application entry point.

Normal Beaker code should not import this module, since it has side effects
(such as loading configuration). It should only be imported by the WSGI
application container.
"""

import logging
import os
import sys

from sqlalchemy.exc import DataError, IntegrityError
from werkzeug.exceptions import HTTPException

from bkr.common import __version__
from bkr.server import config, identity
from bkr.server.app import app
from bkr.server.core.errors import DomainError
from bkr.server.database import session
from bkr.server.flask_util import (
    handle_data_error,
    handle_domain_error,
    handle_http_exception,
    handle_integrity_error,
)

log = logging.getLogger(__name__)

# Load config.
from bkr.log import log_to_stream
from bkr.server.util import load_config

load_config()
log_to_stream(sys.stderr, level=logging.DEBUG)

# Keep the code before the imports, otherwise we'll end up with function names
# not marked as executed (see: Coverage.py FAQ)
if config.get("coverage", False):
    import atexit

    import coverage

    log.debug("Starting coverage analysis")
    cov = coverage.coverage(data_suffix=True, cover_pylib=False, timid=True, omit=["*.kid"])
    cov.start()

    def save_coverage():
        log.debug("Saving coverage")
        cov.stop()
        cov.save()

    atexit.register(save_coverage)


application = app

# Register all routes.
import bkr.server.activities.api
import bkr.server.activities.pages
import bkr.server.api.csv_exports
import bkr.server.api.csv_imports
import bkr.server.api.job_matrix
import bkr.server.api.jobs
import bkr.server.api.recipes
import bkr.server.api.reserve_workflow
import bkr.server.api.system_actions
import bkr.server.api.system_excluded_families
import bkr.server.api.system_install_options
import bkr.server.api.system_key_values
import bkr.server.api.system_lab_info
import bkr.server.api.systems
import bkr.server.api.task_xml
import bkr.server.api.tasks
import bkr.server.arches.api
import bkr.server.authentication
import bkr.server.configuration.api
import bkr.server.configuration.pages
import bkr.server.csv_export
import bkr.server.csv_import
import bkr.server.devices.api
import bkr.server.devices.pages
import bkr.server.distro_tags.api
import bkr.server.distro_tags.pages
import bkr.server.distro_trees.api
import bkr.server.distro_trees.pages
import bkr.server.distros.api
import bkr.server.distros.pages
import bkr.server.executed_tasks.api
import bkr.server.executed_tasks.pages
import bkr.server.groups.api
import bkr.server.groups.pages
import bkr.server.job_matrix
import bkr.server.jobs.api
import bkr.server.jobs.pages
import bkr.server.key_types.api
import bkr.server.key_types.pages
import bkr.server.labcontroller
import bkr.server.login
import bkr.server.new_job
import bkr.server.os_versions.api
import bkr.server.os_versions.pages
import bkr.server.pools.api
import bkr.server.pools.pages
import bkr.server.power_types.api
import bkr.server.power_types.pages
import bkr.server.products.api
import bkr.server.recipes
import bkr.server.recipesets
import bkr.server.recipetasks
import bkr.server.reserve_system
import bkr.server.reserve_workflow
import bkr.server.retention_tags.api
import bkr.server.retention_tags.pages
import bkr.server.rpc.authentication
import bkr.server.rpc.dispatch
import bkr.server.rpc.distros
import bkr.server.rpc.distrotrees
import bkr.server.rpc.group
import bkr.server.rpc.jobs
import bkr.server.rpc.labcontroller
import bkr.server.rpc.recipes
import bkr.server.rpc.recipesets
import bkr.server.rpc.root
import bkr.server.rpc.systems
import bkr.server.rpc.taskactions
import bkr.server.rpc.tasks
import bkr.server.rpc.user
import bkr.server.rpc.watchdogs
import bkr.server.static_files
import bkr.server.system_feeds
import bkr.server.system_page
import bkr.server.systems.api
import bkr.server.systems.pages
import bkr.server.tasks.api
import bkr.server.tasks.pages
import bkr.server.template_context
import bkr.server.users.api
import bkr.server.users.pages
import bkr.server.watchdogs.api
import bkr.server.watchdogs.pages

# If rlimit_as is defined in the config file then set the limit here.
if config.get("rlimit_as"):
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (config.get("rlimit_as"), config.get("rlimit_as")))


# NOTE: order of before_request/after_request functions is important!
# Flask runs them in the reverse of the order in which they were added.


@app.before_request
def begin_session():
    session.begin()


@app.after_request
def commit_or_rollback_session(response):
    # Matches behaviour of TG's sa_rwt: commit on success or redirect,
    # roll back on error.
    if session.is_active:
        if response.status_code >= 200 and response.status_code < 400:
            session.commit()
        else:
            log.debug("Rolling back for %s response", response.status_code)
            session.rollback()
    return response


@app.after_request
def set_extra_headers(response):
    response.headers.add("X-Beaker-Version", __version__)
    # Most of our request handlers are doing content negotation, so we need to specify
    # "Vary: Accept" header unconditionally.
    response.headers.add("Vary", "Accept")
    return response


@app.teardown_appcontext
def close_session(exception=None):
    try:
        session.close()
    except Exception:
        # If session.close() fails the application is now totally useless:
        # the next request will fail to start a new transaction because we have
        # not closed the old one here. So we kill the entire process with
        # SIGABRT. The application container should spawn a fresh worker to
        # replace this one.
        # Note that the most likely failure here is MemoryError, so we must not
        # do any other work before we abort (not even logging a message)
        # because that could try to allocate, which will just fail again with
        # MemoryError.
        os.abort()


app.register_error_handler(HTTPException, handle_http_exception)
app.register_error_handler(DomainError, handle_domain_error)
app.register_error_handler(IntegrityError, handle_integrity_error)
app.register_error_handler(DataError, handle_data_error)
app.before_request(identity.check_authentication)
app.after_request(identity.update_response)
