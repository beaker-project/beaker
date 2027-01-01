# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import timedelta

from bkr.server import identity
from bkr.server.database import session
from bkr.server.rpc import expose, register
from bkr.server.watchdogs.repository import WatchdogRepository


@register("watchdogs")
class Watchdogs:
    # For XMLRPC methods in this class.
    exposed = True

    # TODO: future cleanup so that the correct error message
    # is given to the client code.
    @identity.require(identity.in_group("admin"))
    @expose
    def extend(self, time):
        """Allow admins to push watchdog times out after an outage"""

        watchdogs = []
        for w in WatchdogRepository(session).list_active():
            assert w.kill_time is not None
            n_kill_time = w.kill_time + timedelta(seconds=time)
            watchdogs.append(
                "R:%s watchdog moved from %s to %s" % (w.recipe_id, w.kill_time, n_kill_time)
            )
            w.kill_time = n_kill_time

        if watchdogs:
            return "\n".join(watchdogs)
        return "No active watchdogs found"
