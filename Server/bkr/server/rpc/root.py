# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.exc import InvalidRequestError

from bkr.common.helpers import ensure_text
from bkr.server.bexceptions import BX
from bkr.server.model import LabController, System
from bkr.server.rpc import expose, register


@register("")
class Root:
    exposed = True

    @expose
    def lab_controllers(self):
        query = LabController.query.filter(LabController.removed.is_(None))
        return [lc.fqdn for lc in query]

    @expose
    def legacypush(self, fqdn=None, inventory=None):
        if not fqdn:
            return 0, "You must supply a FQDN"
        if not inventory:
            return 0, "No inventory data provided"
        try:
            system = System.query.filter(System.fqdn == ensure_text(fqdn)).one()
        except InvalidRequestError:
            raise BX("No such system %s" % fqdn)
        return system.update_legacy(inventory)

    @expose
    def push(self, fqdn=None, inventory=None):
        if not fqdn:
            return 0, "You must supply a FQDN"
        if not inventory:
            return 0, "No inventory data provided"
        try:
            system = System.query.filter(System.fqdn == ensure_text(fqdn)).one()
        except InvalidRequestError:
            raise BX("No such system %s" % fqdn)
        return system.update(inventory)
